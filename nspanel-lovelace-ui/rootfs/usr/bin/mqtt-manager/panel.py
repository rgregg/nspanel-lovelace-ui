from dateutil import tz
import datetime
import threading
import logging
import libs.home_assistant
import libs.panel_cmd
import buttons
from scheduler import Scheduler
import scheduler.trigger as trigger
import time
import babel.dates
from ha_cards import Screensaver, card_factory, detail_open
import ha_control
from firmware import FirmwareUpdater
import device
import doorbell
import homespeak

class LovelaceUIPanel:

    def __init__(self, name_panel, settings_panel, msg_out_queue, use_ha_api=False):
        self.updater = FirmwareUpdater(settings_panel, msg_out_queue, use_ha_api)
        self.use_ha_api = use_ha_api
        # What the device said about itself at startup (custom firmware only; None for a Nextion NSPanel).
        self.device = None
        self._device_checked = False
        try:
            self.buttons = buttons.normalize(settings_panel)
        except ValueError as exc:
            logging.error("Ignoring the buttons setting of panel '%s': %s", name_panel, exc)
            self.buttons = None
        if self.buttons is not None and device.is_custom(settings_panel):
            logging.error("Ignoring the buttons setting of panel '%s': it sets up Tasmota, and model custom has no Tasmota", name_panel)
            self.buttons = None
        self._last_dim_command = None
        self._active_detail = None
        self._last_detail_payload = None
        self.name = name_panel
        self.settings = settings_panel
        self.msg_out_queue = msg_out_queue
        self.sendTopic = self.settings["panelSendTopic"]
        self.recvTopic = self.settings["panelRecvTopic"]
        self.model = self.settings.get("model", "eu")

        self.temp_unit = self.settings.get("temp_unit", "celsius")

        self.current_card = None
        self.privious_cards = []
        self.cards = {}
        self.hidden_cards = {}
        self.screensaver = None
        self.navigate_keys = {}
        self.entity_iids = {}
        # cardDoorbell pages: shown when their doorbell rings, never part of the page carousel.
        self.doorbells = []
        self._doorbell_stream = None
        self._doorbell_warned = False
        # Homespeak's rings and alerts as the notification pop-up (homespeak.py), when the panel opts in.
        target = homespeak.panel_target(name_panel, settings_panel)
        self.homespeak = homespeak.PanelView(target) if target is not None else None

        # generate cards for input settings
        for c in self.settings.get("cards"):
            iid, card = card_factory(self.settings["locale"], c, self)
            if card and self._keep_doorbell(iid, card):
                continue
             # Check if we acually got a card
            if card:
                self.cards[iid] = card
                # collect nav keys of cards
                if card.navigate_key:
                    self.navigate_keys[card.navigate_key] = iid
                # collect iids of entities
                for e in card.get_iid_entities():
                    self.entity_iids[e[0]] = e[1]

        # setup prev and next iids
        top_level_cards = list(self.cards.values())
        card_iids = [card.iid for card in top_level_cards]
        prev_iids = card_iids[-1:] + card_iids[:-1]
        next_iids = card_iids[1:] + card_iids[: 1]
        if len(card_iids) > 1:
            for prev_iids, card, next_iids in zip(prev_iids, top_level_cards, next_iids):
                (card.iid_prev, card.iid_next) = (prev_iids, next_iids)

        # generate cards for input settings
        for c in self.settings.get("hiddenCards", []):
            iid, card = card_factory(self.settings["locale"], c, self)
            if not card or self._keep_doorbell(iid, card):
                continue
            card.hidden = True
            self.hidden_cards[iid] = card
            # collect nav keys of cards
            if card.navigate_key:
                self.navigate_keys[card.navigate_key] = iid
            # collect iids of entities
            for e in card.get_iid_entities():
                self.entity_iids[e[0]] = e[1]

        self.schedule = Scheduler()
        self.schedule.minutely(datetime.time(second=0), self.update_time)
        self.schedule.hourly(datetime.time(
            minute=0, second=0), self.update_date)
        schedule_thread = threading.Thread(target=self.schedule_thread_target)
        schedule_thread.daemon = True
        schedule_thread.start()

        # check if ha state cache is already populated
        ha_control.wait_for_ha_cache()

        #request templates on cards
        if isinstance(self.settings.get("sleepBrightness",""), str) and self.settings.get("sleepBrightness", "").startswith("ha:"):
            libs.home_assistant.cache_template(self.settings.get("sleepBrightness"))
        if isinstance(self.settings.get("screenBrightness",""), str) and self.settings.get("screenBrightness", "").startswith("ha:"):
            libs.home_assistant.cache_template(self.settings.get("screenBrightness"))
        # Subscribe now so the first time/date message already carries the text.
        for key in ("timeAdditionalTemplate", "dateAdditionalTemplate"):
            self.additional_text(key)
        for c in self.cards.values():
            if hasattr(c, "qrcode"):
                if c.qrcode.startswith("ha:"):
                    libs.home_assistant.cache_template(c.qrcode)
            for e in c.entities:
                e.prerender()
        for c in self.hidden_cards.values():
            if hasattr(c, "qrcode"):
                if c.qrcode.startswith("ha:"):
                    libs.home_assistant.cache_template(c.qrcode)
            for e in c.entities:
                e.prerender()
        self.screensaver = Screensaver(self.settings["locale"], self.settings["screensaver"], self)
        if self.screensaver.statusIcon1:
            self.screensaver.statusIcon1.prerender()
        if self.screensaver.statusIcon2:
            self.screensaver.statusIcon2.prerender()
        for e in self.screensaver.entities:
            e.prerender()

        libs.panel_cmd.page_type(self.msg_out_queue, self.sendTopic, "pageStartup")
        self.setup_buttons()

    def _keep_doorbell(self, iid, card):
        """A doorbell page is kept apart from the cards: no navigation leads to it, it is not a default."""
        if not isinstance(card, doorbell.DoorbellCard):
            return False
        card.hidden = True
        self.hidden_cards[iid] = card
        self.doorbells.append(card)
        if card.navigate_key:
            self.navigate_keys[card.navigate_key] = iid
        return True

    def doorbell_supported(self):
        return self.device is not None and self.device.supports("doorbell") and not self.use_ha_api

    def show_doorbell(self, card, reason):
        """The doorbell rang (or a test): show its page, wake the screen, stream the camera."""
        if self.updater.active:
            return
        if not self.doorbell_supported():
            if not self._doorbell_warned:
                logging.warning("Panel '%s': doorbell %s, but the screen %s; not shown", self.name, reason,
                                "has not announced itself yet" if self.device is None else
                                "does not announce the doorbell capability (needs nightstand-screen firmware with it, over MQTT)")
                self._doorbell_warned = True
            return
        now = datetime.datetime.now(tz.gettz(self.settings.get("timeZone", "Europe/Berlin")))
        if not card.pops_up(now):
            logging.info("Panel '%s': doorbell %s (%s), not shown: %s", self.name, reason, card.doorbell,
                         "popup is never" if card.popup == "never" else
                         f"quiet hours ({now:%H:%M} is in {card.quiet_start // 60:02d}:{card.quiet_start % 60:02d}-"
                         f"{card.quiet_end // 60:02d}:{card.quiet_end % 60:02d})")
            return
        logging.info("Panel '%s': doorbell %s (%s), showing %s", self.name, reason, card.doorbell, card.camera)
        if self.current_card is not card:
            if not isinstance(self.current_card, doorbell.DoorbellCard) and self.current_card is not None:
                self.privious_cards.append(self.current_card)
            self.current_card = card
        self.render_current_page(switchPages=True)  # again on a second ring: the screen's timeout starts over
        deadline = time.monotonic() + (card.timeout or 600) + doorbell.SAFETY_MARGIN
        stream = self._doorbell_stream
        if not card.camera:
            return
        if stream is not None and stream.running() and stream.camera == card.camera:
            stream.extend(deadline)
            return
        self._stop_doorbell()
        post = getattr(self, "post", None)
        self._doorbell_stream = doorbell.CameraStream(
            self.name, card.camera, doorbell.screen_size(self.device), doorbell.image_topic(self.sendTopic),
            self.msg_out_queue, deadline, on_deadline=(lambda: post(("DOORBELL:", "deadline"))) if post else None)

    def close_doorbell(self):
        """Leave the doorbell page for the page it replaced (a tap, or its timeout)."""
        self._stop_doorbell()
        if not isinstance(self.current_card, doorbell.DoorbellCard):
            return
        if len(self.privious_cards) == 0:
            self.privious_cards.append(self.screensaver if not self.settings.get("screensaver", {}).get("disable", False)
                                       else self.get_default_card())
        self.current_card = self.privious_cards.pop()
        self.render_current_page(switchPages=True)

    def _stop_doorbell(self):
        stream, self._doorbell_stream = getattr(self, "_doorbell_stream", None), None
        if stream is not None:
            stream.stop()

    def doorbell_event(self, kind):
        """A message for the panel's thread from the doorbell module: "test" (ring from the editor) or
        "deadline" (the page's timeout passed and the screen did not close it)."""
        if kind == "test":
            if self.doorbells:
                self.show_doorbell(self.doorbells[0], "test ring")
            else:
                logging.warning("Panel '%s': doorbell test, but the panel has no cardDoorbell card", self.name)
        elif kind == "deadline":
            self.close_doorbell()

    def homespeak_event(self, state):
        """Homespeak's timers and alerts (every 2 s, from homespeak.Poller): show the one that matters, or go back."""
        view = getattr(self, "homespeak", None)
        if view is None or self.updater.active or self.current_card is None:
            return
        item = view.choose(state, time.monotonic(), doorbell_up=isinstance(self.current_card, doorbell.DoorbellCard))
        if item is None:
            if view.shown is not None:
                view.shown = None
                self.render_current_page(switchPages=True)
            return
        if view.shown is not None and view.shown.key == item.key:
            return
        logging.info("Panel '%s': Homespeak %s %s", self.name, item.kind, item.id)
        view.shown = item
        libs.panel_cmd.page_type(self.msg_out_queue, self.sendTopic, "popupNotify")
        libs.panel_cmd.custom_send(self.msg_out_queue, self.sendTopic, item.message())

    def homespeak_button(self, ident, btype, value):
        """A button on Homespeak's pop-up: the API call (Stop, Snooze, +1 min, Got it), or a close."""
        view = getattr(self, "homespeak", None)
        if view is None:
            return
        if btype == "notifyAction":
            call = homespeak.action(ident, value)
            if call is not None:
                homespeak.send(call)
        view.close(ident, time.monotonic())
        view.shown = None
        self.render_current_page(switchPages=True)

    def setup_buttons(self):
        # Tasmota keeps these across restarts, but the panel may have been offline, or reset, when we last sent them.
        if self.use_ha_api or device.is_custom(self.settings) or self.device is not None:
            return
        for command, payload in buttons.tasmota_commands(getattr(self, "buttons", None)):
            topic = buttons.command_topic(self.sendTopic, command)
            if topic is None:
                logging.warning("Cannot set up the buttons on '%s': panelSendTopic must end in /CustomSend", self.name)
                return
            self.msg_out_queue.put((topic, payload))
            logging.debug("Sent Message to NsPanel (%s): %s", topic, payload)

    def button_event(self, number, gesture):
        logging.info("Button %s %s on panel '%s'", number, gesture, self.name)
        buttons.run_action(getattr(self, "buttons", None), number, gesture, libs.home_assistant.call_service)


    def schedule_thread_target(self):
        while True:
            try:
                self.schedule.exec_jobs()
                if any(isinstance(self.settings.get(key), list) for key in ("sleepBrightness", "screenBrightness")):
                    self.dimmode(only_if_changed=True)
            except Exception:
                logging.exception("Scheduler execution failed for panel '%s'", self.name)
            time.sleep(1)

    def additional_text(self, key):
        # AppDaemon treats these settings as templates, so the "ha:" prefix is optional.
        # The setting name is the update target: ha_event_callback resends time/date on change.
        template = self.settings.get(key)
        if not isinstance(template, str) or not template:
            return ""
        result = libs.home_assistant.get_template(template, key)
        return "" if result is None else str(result)

    def update_time(self):
        use_timezone = tz.gettz(self.settings["timeZone"])
        time_string = datetime.datetime.now(
            use_timezone).strftime(self.settings["timeFormat"])
        libs.panel_cmd.send_time(self.msg_out_queue, self.sendTopic, time_string,
                                 self.additional_text("timeAdditionalTemplate"))

    def update_date(self):
        dateformat = self.settings["dateFormat"]
        date_string = babel.dates.format_date(
            datetime.datetime.now(tz.gettz(self.settings["timeZone"])), dateformat, locale=self.settings["locale"])
        # Like AppDaemon, the extra text follows the date directly (use dateFormat: '' for text only).
        libs.panel_cmd.send_date(self.msg_out_queue, self.sendTopic,
                                 date_string + self.additional_text("dateAdditionalTemplate"))

    def searchCard(self, iid):
        if iid in self.navigate_keys:
            iid = self.navigate_keys[iid]
        if iid in self.cards:
            return self.cards[iid]
        if iid in self.hidden_cards:
            return self.hidden_cards[iid]

    def ha_event_callback(self, entity_id):
        if self.updater.active:
            return
        if entity_id == "timeAdditionalTemplate":
            return self.update_time()
        if entity_id == "dateAdditionalTemplate":
            return self.update_date()
        for card in getattr(self, "doorbells", ()):
            if card.rang(entity_id):
                self.show_doorbell(card, "rang")
        active_detail = getattr(self, "_active_detail", None)
        if active_detail:
            if entity_id == active_detail[1]:
                self._render_detail()
        elif self.current_card and entity_id in self.current_card.get_entities():
            self.render_current_page(requested=True)

        involved_entities = ha_control.calculate_dim_values(
            self.settings.get("sleepTracking"),
            self.settings.get("sleepTrackingZones", ["not_home", "off"]),
            self.settings.get("sleepBrightness"),
            self.settings.get("screenBrightness"),
            self.settings.get("sleepOverride"),
            timezone=self.settings.get("timeZone", "Europe/Berlin"),
            return_involved_entities=True
        )
        if entity_id in involved_entities:
            self.dimmode()


    def _render_detail(self, force=False):
        detail_type, entity_id, panel_id, options = self._active_detail
        payload = detail_open(self.settings["locale"], detail_type, entity_id, panel_id,
                              self.msg_out_queue, sendTopic=self.sendTopic, options_list=options)
        if payload is None:
            return
        if force or payload != self._last_detail_payload:
            command = libs.panel_cmd.entityUpdateDetail2 if detail_type == "popupInSel" else libs.panel_cmd.entityUpdateDetail
            command(self.msg_out_queue, self.sendTopic, payload)
            self._last_detail_payload = payload

    def render_current_page(self, switchPages=False, requested=False, force=False):
        if self.updater.active:
            return
        if not self.current_card:
            return
        view = getattr(self, "homespeak", None)
        if view is not None and view.shown is not None:
            if not (switchPages or force):
                return  # Homespeak's pop-up is up: the page under it is drawn again when it goes
            view.shown = None  # another page took the screen: the next poll shows the pop-up again if it still applies
        if switchPages or force:
            self._active_detail = None
            self._last_detail_payload = None
            if not isinstance(self.current_card, doorbell.DoorbellCard):
                self._stop_doorbell()  # the camera stops the moment the page closes
        if (switchPages or force) and self.current_card is self.screensaver:
            self.screensaver.invalidate()
        elif (switchPages or force) and hasattr(self.current_card, "invalidate"):
            # Cards that only send what changed (cardData) start over on a new page view.
            self.current_card.invalidate()
        if switchPages:
            libs.panel_cmd.page_type(self.msg_out_queue, self.sendTopic, self.current_card.type)
        if requested or switchPages:
            self.current_card.render()

    def dimmode(self, only_if_changed=False):
        if self.updater.active:
            return
        # send dimmode
        dimValue, dimValueNormal = ha_control.calculate_dim_values(
            self.settings.get("sleepTracking"),
            self.settings.get("sleepTrackingZones", ["not_home", "off"]),
            self.settings.get("sleepBrightness"),
            self.settings.get("screenBrightness"),
            self.settings.get("sleepOverride"),
            timezone=self.settings.get("timeZone", "Europe/Berlin"),
        )

        backgroundColor = self.settings.get("defaultBackgroundColor", "ha-dark")
        if backgroundColor == "ha-dark":
            backgroundColor = 6371
        elif backgroundColor == "black":
            backgroundColor = 0
        fontColor = ""
        featExperimentalSliders = self.settings.get("featExperimentalSliders", 0)
        command = (dimValue, dimValueNormal, backgroundColor, fontColor, featExperimentalSliders)
        if not only_if_changed or command != self._last_dim_command:
            libs.panel_cmd.dimmode(self.msg_out_queue, self.sendTopic, *command)
            self._last_dim_command = command

    def on_device_announced(self, info):
        """Keep and log what the device said about itself; warn when it does not match the panel's model."""
        changed = info != self.device or not self._device_checked
        self.device = info
        device.remember(self.name, info)
        self._device_checked = True
        if not changed:
            return
        if info is not None:
            logging.info("Panel '%s': %s", self.name, info.describe())
            if getattr(self, "doorbells", None) and not info.supports("doorbell"):
                logging.warning("Panel '%s' has a cardDoorbell card, but its device does not announce the doorbell "
                                "capability; the doorbell page will not be shown", self.name)
            if device.is_custom(self.settings) and not info.supports("cardData") and any(
                    c.type == "cardData" for c in list(self.cards.values()) + list(self.hidden_cards.values())):
                logging.warning("Panel '%s' has cardData cards, but its device does not announce cardData", self.name)
        elif device.is_custom(self.settings):
            logging.warning("Panel '%s' is configured as model custom, but its device did not announce itself "
                            "(event,startup without device=); check its firmware", self.name)

    def get_default_card(self):
        defaultCard = self.settings.get("defaultCard")
        if defaultCard and "." in defaultCard:
            card = self.searchCard(defaultCard.split(".")[1])
            if card:
                return card
        return list(self.cards.values())[0]

    def customrecv_event_callback(self, msg):
        if msg.startswith("event,frameAck,"):  # one per doorbell camera frame: not logged
            stream = getattr(self, "_doorbell_stream", None)
            if stream is not None:
                try:
                    stream.ack(int(msg.split(",")[2]))
                except ValueError:
                    pass
            return
        logging.debug("Recv Message from NsPanel (%s): %s", self.name, msg)
        device.heard(self.name)
        msg = msg.split(",")
        if len(msg) < 2:
            logging.error("Malformed panel message on '%s': %s", self.name, msg)
            return
        if msg[0] == "event" and msg[1] == "startup" and len(msg) >= 4:
            self.on_device_announced(device.parse_startup(msg))
            self.current_card = (self.get_default_card() if self.settings.get("screensaver", {}).get("disable", False) else self.screensaver)
            if self.updater.startup(msg, self.device):
                return
        if msg[0] == "event" and msg[1] == "buttonPress2":
            result = self.updater.button(msg)
            if result == "resume":
                self.customrecv_event_callback("event,startup")
                return
            if result is not None:
                return
        if self.updater.active:
            return
        # run action based on received command
        if msg[0] == "event":
            if msg[1] == "startup":
                self.setup_buttons()
                self.update_date()
                self.update_time()

                if self.settings.get("screensaver", {}).get("disable", False):
                    self.current_card = self.get_default_card()
                else:
                    self.current_card = self.screensaver
                self.render_current_page(switchPages=True)

                # send sleepTimeout
                sleepTimeout = self.settings.get("sleepTimeout", 20)
                if self.current_card.config.get("sleepTimeout"):
                    sleepTimeout = self.current_card.config.get("sleepTimeout")
                libs.panel_cmd.timeout(self.msg_out_queue, self.sendTopic, sleepTimeout)
                self.dimmode()

            if msg[1] == "sleepReached":
                if self.settings.get("screensaver", {}).get("disable", False):
                    # No screensaver: after the timeout the panel goes back to its default card.
                    self.privious_cards = []
                    self.current_card = self.get_default_card()
                else:
                    self.privious_cards.append(self.current_card)
                    self.current_card = self.screensaver
                self.render_current_page(switchPages=True)
            if msg[1] == "renderCurrentPage":
                self.render_current_page(requested=True, force=True)
            if msg[1] == "buttonPress2":
                if len(msg) < 4:
                    logging.error("Malformed buttonPress2 payload on '%s': %s", self.name, msg)
                    return
                entity_id = msg[2]
                if entity_id == "":
                    return
                btype = msg[3]
                value = msg[4] if len(msg) > 4 else None
                entity_config = {}
                action_context = {
                    "panel": self.name,
                    "btype": btype,
                    "value": value,
                }
                view = getattr(self, "homespeak", None)
                if entity_id == "popupNotify" and btype == "bExit" and view is not None and view.shown is not None:
                    # the pop-up's X names the page, not the entity
                    self.homespeak_button(view.shown.ident, btype, value)
                    return
                if entity_id.startswith(homespeak.PREFIX):
                    self.homespeak_button(entity_id, btype, value)
                    return
                if btype == "bExit" and entity_id == "cardDoorbell":
                    # Only while the doorbell page is up: a late close must not pop the page history again.
                    self.close_doorbell()
                    return
                if btype == "bExit":
                    if entity_id in ["screensaver", "screensaver2", "screensaver3"] and self.settings.get("screensaver").get("doubleTapToUnlock") and value == "1":
                        return

                    # in case privious_cards is empty add a default card
                    if len(self.privious_cards) == 0:
                        self.privious_cards.append(self.get_default_card())

                    if self.settings.get("defaultCard") and entity_id in ["screensaver", "screensaver2", "screensaver3"]:
                        logging.debug("Defaulting to card %s", self.settings.get("defaultCard"))
                        self.privious_cards = [self.get_default_card()]

                    self.current_card = self.privious_cards.pop()
                    self.render_current_page(switchPages=True)
                    return

                # replace iid with real entity id
                if entity_id.startswith("iid."):
                    iid = entity_id.split(".")[1]
                    for e in self.current_card.entities:
                        if e.iid == iid:
                            entity_id = e.entity_id
                            entity_config = e.config

                match btype:
                    case 'button':
                        match entity_id.split(".")[0]:
                            # handle internal stuff
                            case 'navigate':
                                card_iid = entity_id.split(".")[1]
                                if card_iid == "UP":
                                    if len(self.privious_cards) == 0:
                                        self.privious_cards.append(self.get_default_card())
                                    self.current_card = self.privious_cards.pop()
                                    self.render_current_page(switchPages=True)
                                else:
                                    self.privious_cards.append(self.current_card)
                                    self.current_card = self.searchCard(card_iid)
                                    self.render_current_page(switchPages=True)
                            # send ha stuff to ha
                            case _:
                                ha_control.handle_buttons(
                                    entity_id,
                                    btype,
                                    value,
                                    entity_config=entity_config,
                                    action_context=action_context,
                                )
                    case 'cardUnlock-unlock':
                        card_iid = entity_id.split(".")[1]
                        if int(self.current_card.config.get("pin")) == int(value):
                            self.privious_cards.append(self.current_card)
                            self.current_card = self.searchCard(card_iid)
                            self.render_current_page(switchPages=True)
                    case 'mode-light':
                        ha_control.handle_buttons(
                            entity_id,
                            btype,
                            value,
                            entity_config=entity_config,
                            action_context=action_context,
                        )
                    case _:
                        ha_control.handle_buttons(
                            entity_id,
                            btype,
                            value,
                            action_context=action_context,
                        )

            if msg[1] == "pageOpenDetail":
                if len(msg) < 4:
                    logging.error("Malformed pageOpenDetail payload on '%s': %s", self.name, msg)
                    return
                entity_id = msg[3]
                effectList = None
                # replace iid with real entity id
                if entity_id.startswith("iid."):
                    iid = entity_id.split(".")[1]
                    for e in self.current_card.entities:
                        if e.iid == iid:
                            entity_id = e.entity_id
                            if entity_id.startswith("light"):
                                effectList = e.config.get("effectList")
                self._active_detail = (msg[2], entity_id, msg[3], effectList)
                self._last_detail_payload = None
                self._render_detail(force=True)
