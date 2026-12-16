import imaplib
import ssl
from datetime import UTC, date, datetime, timedelta
from email import message_from_bytes, policy
from email.utils import parseaddr

from pydantic import BaseModel, Field, SecretStr

from ...application.pipeline import html_to_markdown
from ...domain.models import HikmaError, Item

# Not strftime: IMAP needs English month names whatever the system language is.
_MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


class EmailConnector:
    kind = "email"
    label = "Newsletters by email (IMAP)"
    help = (
        "Reads one mailbox folder without changing it. Use a mailbox only for newsletters: "
        "the password opens all of it. Gmail needs an app password."
    )
    private_by_default = True
    interval_minutes = 60
    cost_per_item_usd = 0.0

    class Config(BaseModel):
        host: str = Field(title="IMAP server", min_length=1, examples=["imap.gmail.com"])
        username: str = Field(title="Email address", min_length=1)
        password: SecretStr = Field(title="App password", min_length=1)
        folder: str = Field("INBOX", title="Folder or label", pattern=r'^[^"\\\r\n]+$')
        senders: str = Field("", title="Only these senders", description="Addresses or domains, separated by commas")
        days: int = Field(14, title="Days to look back", ge=1, le=365)

    def uri(self, config) -> str:
        return f"imap://{config.host}/{config.folder}"

    def fetch(self, config, limit):
        wanted = [s.strip().lower() for s in config.senders.split(",") if s.strip()]
        since = date.today() - timedelta(days=config.days)
        try:
            with imaplib.IMAP4_SSL(config.host, timeout=30, ssl_context=ssl.create_default_context()) as box:
                box.login(config.username, config.password.get_secret_value())
                status, _ = box.select(f'"{config.folder}"', readonly=True)
                if status != "OK":
                    raise HikmaError(f"no folder named {config.folder!r}")
                _, found = box.search(None, f"SINCE {since.day}-{_MONTHS[since.month - 1]}-{since.year}")
                items = []
                for number in reversed(found[0].split()):
                    if limit and len(items) >= limit:
                        break
                    if wanted:
                        sender = self._get(box, number, "(BODY.PEEK[HEADER.FIELDS (FROM)])")
                        address = parseaddr(str(sender["From"] or ""))[1].lower()
                        if not any(address == w or address.endswith(("@" + w.lstrip("@"), "." + w)) for w in wanted):
                            continue
                    items.append(self._item(self._get(box, number, "(BODY.PEEK[])")))
                return items
        except imaplib.IMAP4.error as e:
            raise HikmaError("the mail server refused the login or request") from e
        except (OSError, ssl.SSLError) as e:
            raise HikmaError(f"could not reach the mail server: {type(e).__name__}") from e

    @staticmethod
    def _get(box, number, what):
        _, data = box.fetch(number, what)
        raw = next((part[1] for part in data if isinstance(part, tuple)), b"")
        return message_from_bytes(raw, policy=policy.default)

    @staticmethod
    def _item(mail) -> Item:
        part = mail.get_body(("html", "plain"))
        text = ""
        if part:
            try:
                text = part.get_content()
            except (LookupError, UnicodeError):  # unknown or wrong charset
                text = (part.get_payload(decode=True) or b"").decode("utf-8", "replace")
            if part.get_content_type() == "text/html":
                text = html_to_markdown(text)  # without images: they tell the sender you opened it
        name, address = parseaddr(str(mail["From"] or ""))
        try:
            when = mail["Date"].datetime
            when = when if when is None or when.tzinfo else when.replace(tzinfo=UTC)
        except (AttributeError, ValueError):
            when = None
        subject = str(mail["Subject"] or "")
        key = str(mail["Message-ID"] or "").strip() or f"{address}|{subject}|{when or datetime.min}"
        text = text.replace("![", "[")  # plain text can carry a Markdown image as well
        return Item(external_id=key, title=subject, text=text, author=name or address, published=when)
