import os
import logging
import traceback
from flask import Flask
from flask_mail import Mail, Message
from dotenv import load_dotenv

logger = logging.getLogger(__name__)


load_dotenv()

app = Flask(__name__)

# SMTP CONFIG
app.config.update(
    MAIL_SERVER=os.getenv("MAIL_SERVER"),
    MAIL_PORT=int(os.getenv("MAIL_PORT")),
    MAIL_USE_TLS=True,
    MAIL_USE_SSL=False,
    MAIL_USERNAME=os.getenv("MAIL_USERNAME"),
    MAIL_PASSWORD=os.getenv("MAIL_PASSWORD"),
    MAIL_DEFAULT_SENDER=os.getenv("MAIL_DEFAULT_SENDER"),
    MAIL_DEFAULT_SENDER_FORGOT_PASSWORD=os.getenv("MAIL_DEFAULT_SENDER_FORGOT_PASSWORD"),
)

mail = Mail()
mail.init_app(app)     # <-- REGISTER HERE


# ---------------- EMAIL SERVICE ---------------- #

class EmailService:
    @staticmethod
    def send_text_email(app, subject, recipients, body):
        try:
            with app.app_context():
                msg = Message(
                    subject=subject,
                    recipients=recipients,
                    body=body
                )
                mail.send(msg)
            logger.info("[EmailService] Plain email sent to: %s", recipients)
            print("Email sent to:", recipients)
            return True, "Email sent"

        except Exception as e:
            logger.error(
                "[EmailService] Failed to send plain email to %s: %s\n%s",
                recipients, e, traceback.format_exc()
            )
            print("Email error:", e)
            return False, str(e)

    @staticmethod
    def send_html_email(app, subject, recipients, body, html_body, sender=None):
        try:
            with app.app_context():
                msg = Message(
                    subject=subject,
                    recipients=recipients,
                    body=body,
                    html=html_body,
                    sender=sender
                )
                mail.send(msg)
            logger.info("[EmailService] HTML email sent to: %s", recipients)
            print("HTML email sent to:", recipients)
            return True, "Email sent"

        except Exception as e:
            logger.error(
                "[EmailService] Failed to send HTML email to %s: %s\n%s",
                recipients, e, traceback.format_exc()
            )
            print("HTML email error:", e)
            return False, str(e)

    @staticmethod
    def send_email_with_attachment(app, subject, recipients, body, attachment_data, attachment_filename, attachment_content_type='application/pdf', html_body=None):
        try:
            logger.info(
                "[EmailService] Attempting to send attachment email to %s via %s:%s (user=%s)",
                recipients,
                app.config.get('MAIL_SERVER'),
                app.config.get('MAIL_PORT'),
                app.config.get('MAIL_USERNAME'),
            )
            with app.app_context():
                msg = Message(
                    subject=subject,
                    recipients=recipients,
                    body=body,
                    html=html_body
                )
                msg.attach(
                    filename=attachment_filename,
                    content_type=attachment_content_type,
                    data=attachment_data
                )
                mail.send(msg)
            logger.info("[EmailService] Attachment email successfully sent to: %s", recipients)
            print("Email with attachment sent to:", recipients)
            return True, "Email sent with attachment"

        except Exception as e:
            logger.error(
                "[EmailService] Failed to send attachment email to %s: %s\n%s",
                recipients, e, traceback.format_exc()
            )
            print("Email attachment error:", e)
            return False, str(e)


def test_email(to_address: str = "test@yopmail.com") -> None:
    """Quick smoke-test: send a plain email using the standalone email_app config."""
    success, msg = EmailService.send_text_email(
        app,
        subject="[Validation360] SMTP Test",
        recipients=[to_address],
        body="This is a test email from Validation360 SMTP2GO configuration."
    )
    print(f"Result: success={success}, msg={msg}")

print("SERVER:", app.config['MAIL_SERVER'])
print("USERNAME:", app.config['MAIL_USERNAME'])
print("DEFAULT SENDER:", app.config['MAIL_DEFAULT_SENDER'])


if __name__ == "__main__":
    app.run(debug=True)