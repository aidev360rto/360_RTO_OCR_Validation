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
    MAIL_DEFAULT_SENDER=os.getenv("MAIL_DEFAULT_SENDER", "support@validation360.au"),
    MAIL_DEFAULT_SENDER_FORGOT_PASSWORD=os.getenv("MAIL_DEFAULT_SENDER_FORGOT_PASSWORD", "support@validation360.au"),
    MAIL_DEFAULT_SENDER_DEFAULT_PASSWORD=os.getenv("MAIL_DEFAULT_SENDER_DEFAULT_PASSWORD", "support@validation360.au"),
)

mail = Mail()
mail.init_app(app)     # <-- REGISTER HERE

# BCC address — receives a silent copy of every outgoing email
BCC_ADDRESS = os.getenv("MAIL_BCC_ADDRESS", "reports@validation360.au")


# ---------------- EMAIL SERVICE ---------------- #

class EmailService:
    @staticmethod
    def send_text_email(app, subject, recipients, body, bcc=None):
        try:
            with app.app_context():
                msg = Message(
                    subject=subject,
                    recipients=recipients,
                    body=body,
                    bcc=bcc or []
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
    def send_html_email(app, subject, recipients, body, html_body, sender=None, bcc=None):
        try:
            with app.app_context():
                msg = Message(
                    subject=subject,
                    recipients=recipients,
                    body=body,
                    html=html_body,
                    sender=sender,
                    bcc=bcc or []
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
    def send_email_with_attachment(app, subject, recipients, body, attachment_data, attachment_filename, attachment_content_type='application/pdf', html_body=None, bcc=None):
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
                    html=html_body,
                    bcc=bcc or []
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

    @staticmethod
    def send_demo_credentials_email(app, email, password, first_name, login_url, html_body):
        """
        Send welcome email with login credentials for auto-created demo / buy-credits users.
        Uses the welcome_email.html template rendered by the caller.
        """
        subject = "Welcome to Validation360 - Your Account Details"
        body = (
            f"Hello {first_name},\n\n"
            "We're excited to have you on board. We have created a secure account for you "
            "so you can continue your assessment upgrade and access all premium features.\n\n"
            "Your Login Credentials:\n"
            f"Email: {email}\n"
            f"Default Password: {password}\n\n"
            f"Login to your account: {login_url}\n\n"
            "Note: For security reasons, we recommend changing your password after your first login.\n\n"
            "Best regards,\n"
            "The Validation360 Team"
        )
        sender = app.config.get('MAIL_DEFAULT_SENDER_DEFAULT_PASSWORD') or os.getenv(
            'MAIL_DEFAULT_SENDER_DEFAULT_PASSWORD'
        )
        return EmailService.send_html_email(
            app, subject, [email], body, html_body, sender=sender
        )

    @staticmethod
    def send_welcome_email(app, email, password, base_url, set_password_url=None):
        """
        Send a welcome email with login credentials for auto-registered users.
        Supports set_password_url so users can set/update their password immediately.
        """
        try:
            subject = "Welcome to Validation360 - Your Account Details"
            action_url = set_password_url or f"{base_url}/login"
            button_label = "Set Your Password & Login" if set_password_url else "Login to Dashboard"
            subtext = (
                'Click above to set your password right away and access your dashboard. Alternatively, you can <a href="' + base_url + '/login" style="color:#144066; font-weight:bold;">login to your dashboard</a> using the temporary password.'
                if set_password_url else
                'Note: For security reasons, we recommend changing your password after your first login.'
            )
            body = (
                f"Hello,\n\n"
                f"Your account has been created successfully.\n\n"
                f"Login Credentials:\n"
                f"Email: {email}\n"
                f"Temporary Password: {password}\n\n"
                f"Set your password right away: {action_url}\n\n"
                f"Thank you,\n"
                f"Validation360 Team"
            )
            html_body = f"""
            <!DOCTYPE html>
            <html lang="en">
            <head>
                <meta charset="UTF-8">
                <meta name="viewport" content="width=device-width, initial-scale=1.0">
                <title>Welcome to Validation360</title>
            </head>
            <body style="margin:0; padding:0; background-color:#f4f6f8; font-family: 'Segoe UI', Arial, sans-serif;">
                <table width="100%" cellpadding="0" cellspacing="0" border="0" style="background-color:#f4f6f8; padding:40px 0;">
                    <tr>
                        <td align="center">
                            <table width="600" cellpadding="0" cellspacing="0" border="0" style="background-color:#ffffff; border-radius:12px; overflow:hidden; border:1px solid #e0e0e0; box-shadow: 0 4px 12px rgba(0,0,0,0.05);">
                                <tr>
                                    <td style="background-color:#0f2c4a; padding:30px; text-align:center;">
                                        <h1 style="color:#ffffff; margin:0; font-size:24px; font-weight:bold; letter-spacing: 0.5px;">Validation360</h1>
                                    </td>
                                </tr>
                                <tr>
                                    <td style="padding:40px; color:#333333; font-size:16px; line-height:1.6;">
                                        <h2 style="color:#0f2c4a; margin-top:0; font-size:20px;">Welcome to Validation360!</h2>
                                        <p>Your account has been created successfully. We're excited to have you on board! You can now access all premium features and manage your assessments.</p>
                                        
                                        <div style="background-color:#f8faff; border:1px solid #d0dae5; border-radius:8px; padding:25px; margin:30px 0;">
                                            <p style="margin:0 0 10px 0; color:#5f6f7d; font-size:14px; font-weight:bold; text-transform:uppercase;">Your Login Credentials</p>
                                            <table width="100%" cellpadding="0" cellspacing="0" border="0">
                                                <tr>
                                                    <td style="padding:5px 0; color:#243645;"><strong>Email:</strong></td>
                                                    <td style="padding:5px 0; color:#243645;">{email}</td>
                                                </tr>
                                                <tr>
                                                    <td style="padding:5px 0; color:#243645;"><strong>Temporary Password:</strong></td>
                                                    <td style="padding:5px 0; color:#243645; font-family: monospace; font-size: 18px; letter-spacing: 1px;"><strong>{password}</strong></td>
                                                </tr>
                                            </table>
                                        </div>
                                        
                                        <p style="text-align:center; margin:35px 0;">
                                            <a href="{action_url}" style="background-color:#144066; color:#ffffff; padding:15px 35px; text-decoration:none; border-radius:30px; display:inline-block; font-weight:bold; font-size:16px; box-shadow: 0 4px 8px rgba(20,64,102,0.2);">{button_label}</a>
                                        </p>
                                        
                                        <p style="color:#666; font-size:14px; text-align:center;">{subtext}</p>
                                        
                                        <hr style="border:0; border-top:1px solid #eee; margin:35px 0;">
                                        
                                        <p style="margin-bottom:0;">Best regards,<br><strong style="color:#0f2c4a;">The Validation360 Team</strong></p>
                                    </td>
                                </tr>
                                <tr>
                                    <td style="background-color:#f9fafb; padding:20px; text-align:center; border-top:1px solid #eeeeee;">
                                        <p style="color:#999; font-size:12px; margin:0;">&copy; 2026 Validation360. All rights reserved.</p>
                                    </td>
                                </tr>
                            </table>
                        </td>
                    </tr>
                </table>
            </body>
            </html>
            """
            sender = app.config.get('MAIL_DEFAULT_SENDER_DEFAULT_PASSWORD')
            return EmailService.send_html_email(app, subject, [email], body, html_body, sender=sender)
        except Exception as e:
            logger.error(f"[EmailService] Failed to send welcome email to {email}: {e}")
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