import os
from flask import Flask
from flask_mail import Mail, Message
from dotenv import load_dotenv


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
            print("Email sent to:", recipients)
            return True, "Email sent"

        except Exception as e:
            print("Email error:", e)
            return False, str(e)

    @staticmethod
    def send_email_with_attachment(app, subject, recipients, body, attachment_data, attachment_filename, attachment_content_type='application/pdf'):
        try:
            with app.app_context():
                msg = Message(
                    subject=subject,
                    recipients=recipients,
                    body=body
                )
                msg.attach(
                    filename=attachment_filename,
                    content_type=attachment_content_type,
                    data=attachment_data
                )
                mail.send(msg)
            print("Email with attachment sent to:", recipients)
            return True, "Email sent with attachment"

        except Exception as e:
            print("Email attachment error:", e)
            return False, str(e)

print("SERVER:", app.config['MAIL_SERVER'])
print("USERNAME:", app.config['MAIL_USERNAME'])
print("DEFAULT SENDER:", app.config['MAIL_DEFAULT_SENDER'])


if __name__ == "__main__":
    app.run(debug=True)