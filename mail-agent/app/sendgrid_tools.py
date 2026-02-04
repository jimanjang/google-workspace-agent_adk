from sendgrid import SendGridAPIClient
from sendgrid.helpers.mail import (
    Mail,
    Attachment,
    FileContent,
    FileName,
    FileType,
    Disposition,
)
import os
import dotenv
import logging
from typing import Optional
import base64

dotenv.load_dotenv()

logger = logging.getLogger(__name__)


def send_email_via_sendgrid(
    from_email: str,
    to_email: str,
    subject: str,
    html_content: str,
    plain_content: str = None,
    attachments: list = None,
) -> Optional[str]:
    """Send an email using SendGrid.

    Args:
        from_email: The email address to send from
        to_email: The recipient email address
        subject: The subject of the email
        html_content: The HTML body content of the email
        plain_content: The plain text body content of the email (optional but recommended)
        attachments: List of dictionaries {"filename": str, "content": bytes/str, "type": str}

    Returns:
        None
    """

    sendgrid_api_key = os.getenv("SENDGRID_API_KEY")

    message = Mail(
        from_email=from_email,
        to_emails=to_email,
        subject=subject,
        html_content=html_content,
        plain_text_content=plain_content,
    )

    if attachments:
        for att in attachments:
            # Convert content to a base64 string if it's bytes
            content = att["content"]
            if isinstance(content, str):
                # Assume it is already base64-encoded, otherwise encode plain text
                # Encode when plain text is provided
                try:
                    # Try decoding to confirm base64; if it fails, treat as plain text
                    base64.b64decode(content, validate=True)
                    encoded_content = content
                except (ValueError, base64.binascii.Error):
                    encoded_content = base64.b64encode(content.encode("utf-8")).decode()
            elif isinstance(content, bytes):
                encoded_content = base64.b64encode(content).decode()
            else:
                continue

            attachment = Attachment()
            attachment.file_content = FileContent(encoded_content)
            attachment.file_type = FileType(att.get("type", "text/plain"))
            attachment.file_name = FileName(att.get("filename", "attachment.txt"))
            attachment.disposition = Disposition("attachment")
            message.add_attachment(
                attachment
            )  # Changed from message.attachment = attachment to message.add_attachment(attachment)

    try:
        # Configure API key (direct input or environment variable)
        sg = SendGridAPIClient(sendgrid_api_key)
        response = sg.send(message)

        logger.info(f"Email sent successfully, status code: {response.status_code}")

    except Exception as e:
        logger.error(f"SendGrid error occurred: {e}")
