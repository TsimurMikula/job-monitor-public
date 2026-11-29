"""Deliver messages to the owner's chat via the Telegram Bot API."""

import time

import requests


class TelegramSender:
    def __init__(self, token: str, chat_id: str, sleep=time.sleep):
        self.url = f"https://api.telegram.org/bot{token}/sendMessage"
        self.chat_id = chat_id
        self.sleep = sleep
        self.sent = 0

    def send(self, text: str) -> None:
        if self.sent:
            self.sleep(1.1)  # stay well under Telegram's per-chat rate limit
        for attempt in range(2):
            r = requests.post(self.url, timeout=20, json={
                "chat_id": self.chat_id, "text": text, "parse_mode": "HTML",
                "link_preview_options": {"is_disabled": True},
            })
            if r.status_code == 429 and attempt == 0:
                self.sleep(int(r.json().get("parameters", {}).get("retry_after", 5)) + 1)
                continue
            if r.status_code != 200:
                # never echo the URL: it contains the bot token
                raise RuntimeError(f"Telegram HTTP {r.status_code}: {r.text[:200]}")
            self.sent += 1
            return


class PrintSender:
    """Dry run: print instead of sending."""

    def __init__(self):
        self.messages: list[str] = []

    def send(self, text: str) -> None:
        self.messages.append(text)
        print("----\n" + text, flush=True)
