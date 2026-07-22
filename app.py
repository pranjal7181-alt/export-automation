import os
import re
import smtplib
from datetime import datetime
from email.message import EmailMessage

import pandas as pd
from dotenv import load_dotenv
from flask import Flask, render_template, request, send_file
from werkzeug.utils import secure_filename


# Load values from the .env file.
load_dotenv()

app = Flask(__name__)


# -------------------- CONFIGURATION --------------------

UPLOAD_FOLDER = "uploads"
DATA_FOLDER = "data"
PRESENTATION_FILE = "presentation.pdf"

VALIDATED_FILE = os.path.join(
    DATA_FOLDER,
    "validated_contacts.csv",
)

REPORT_FILE = os.path.join(
    DATA_FOLDER,
    "email_report.csv",
)

ALLOWED_CSV_EXTENSIONS = {"csv"}
ALLOWED_ATTACHMENT_EXTENSIONS = {
    "pdf",
    "ppt",
    "pptx",
    "doc",
    "docx",
}

app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER

os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(DATA_FOLDER, exist_ok=True)


# -------------------- HELPER FUNCTIONS --------------------

def allowed_csv_file(filename):
    """Return True when the uploaded file is a CSV file."""
    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower()
        in ALLOWED_CSV_EXTENSIONS
    )


def allowed_attachment(filename):
    """Return True for supported campaign attachment formats."""
    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower()
        in ALLOWED_ATTACHMENT_EXTENSIONS
    )


def is_valid_email(email):
    """Validate an email address using a basic syntax pattern."""
    pattern = (
        r"^[A-Za-z0-9._%+-]+@"
        r"[A-Za-z0-9.-]+\.[A-Za-z]{2,}$"
    )

    return bool(
        re.match(
            pattern,
            str(email).strip(),
        )
    )


def classify_email(email):
    """Classify valid emails as Personal or Business."""
    email = str(email).lower().strip()

    if not is_valid_email(email):
        return "Invalid"

    personal_domains = {
        "gmail.com",
        "yahoo.com",
        "outlook.com",
        "hotmail.com",
        "icloud.com",
        "rediffmail.com",
        "proton.me",
        "protonmail.com",
    }

    domain = email.split("@", 1)[1]

    if domain in personal_domains:
        return "Personal"

    return "Business"


def load_validated_contacts():
    """Read the validated contacts CSV if it exists."""
    if not os.path.exists(VALIDATED_FILE):
        return None

    try:
        return pd.read_csv(VALIDATED_FILE)

    except Exception:
        return None


def normalize_report_dataframe(dataframe):
    """
    Convert old and new report column names into the names used by
    reports.html: email, status, message and timestamp.
    """
    dataframe = dataframe.copy()

    rename_map = {}

    if "send_status" in dataframe.columns:
        rename_map["send_status"] = "status"

    if "sent_at" in dataframe.columns:
        rename_map["sent_at"] = "timestamp"

    dataframe = dataframe.rename(columns=rename_map)

    required_columns = [
        "email",
        "status",
        "message",
        "timestamp",
    ]

    for column in required_columns:
        if column not in dataframe.columns:
            dataframe[column] = ""

    # The Reports UI uses the word Delivered.
    dataframe["status"] = (
        dataframe["status"]
        .fillna("")
        .astype(str)
        .replace(
            {
                "Sent": "Delivered",
                "sent": "Delivered",
                "Success": "Delivered",
                "success": "Delivered",
            }
        )
    )

    return dataframe


def send_presentation(
    receiver_email,
    receiver_name,
    subject="Singing Bowls Export Presentation",
    email_content=None,
    attachment_path=None,
):
    """Send one campaign email using Gmail SMTP."""
    sender_email = os.getenv("EMAIL_ADDRESS")
    app_password = os.getenv("EMAIL_PASSWORD")

    if not sender_email or not app_password:
        return (
            False,
            "Gmail credentials are missing in the .env file.",
        )

    if attachment_path is None:
        attachment_path = PRESENTATION_FILE

    if not os.path.exists(attachment_path):
        return False, "Presentation file was not found."

    name = (
        receiver_name
        if receiver_name
        and str(receiver_name).lower() != "nan"
        else "Sir/Madam"
    )

    if not email_content:
        email_content = f"""Dear {name},

I hope you are doing well.

Please find attached our presentation regarding Singing Bowls and related export opportunities.

We would be happy to discuss product details, pricing, availability and business requirements with you.

Thank you for your time.

Regards,
Export Automation Team
"""

    message = EmailMessage()
    message["From"] = sender_email
    message["To"] = receiver_email
    message["Subject"] = subject
    message.set_content(email_content)

    try:
        with open(attachment_path, "rb") as attachment:
            attachment_data = attachment.read()

        attachment_name = os.path.basename(attachment_path)

        message.add_attachment(
            attachment_data,
            maintype="application",
            subtype="octet-stream",
            filename=attachment_name,
        )

        with smtplib.SMTP_SSL(
            "smtp.gmail.com",
            465,
        ) as smtp:
            smtp.login(
                sender_email,
                app_password,
            )
            smtp.send_message(message)

        return True, "Email sent successfully."

    except Exception as error:
        return False, str(error)


# -------------------- PAGE ROUTES --------------------

@app.route("/")
def home():
    return render_template("home.html")


@app.route(
    "/upload",
    methods=["GET", "POST"],
)
def upload():
    if request.method == "GET":
        return render_template("upload.html")

    if "csvfile" not in request.files:
        return "No file selected."

    file = request.files["csvfile"]

    if file.filename == "":
        return "Please choose a CSV file."

    if not allowed_csv_file(file.filename):
        return "Only CSV files are allowed."

    filename = secure_filename(file.filename)

    upload_path = os.path.join(
        app.config["UPLOAD_FOLDER"],
        filename,
    )

    file.save(upload_path)

    try:
        dataframe = pd.read_csv(upload_path)

    except Exception as error:
        return f"Unable to read CSV file: {error}"

    dataframe.columns = (
        dataframe.columns
        .str.strip()
        .str.lower()
    )

    if "email" not in dataframe.columns:
        return "CSV must contain an email column."

    if "name" not in dataframe.columns:
        dataframe["name"] = ""

    if "company" not in dataframe.columns:
        dataframe["company"] = ""

    dataframe["email"] = (
        dataframe["email"]
        .fillna("")
        .astype(str)
        .str.strip()
        .str.lower()
    )

    # Remove empty and duplicate email addresses.
    dataframe = dataframe[
        dataframe["email"] != ""
    ]

    dataframe = dataframe.drop_duplicates(
        subset=["email"],
        keep="first",
    )

    dataframe["status"] = dataframe["email"].apply(
        lambda email: (
            "Valid"
            if is_valid_email(email)
            else "Invalid"
        )
    )

    dataframe["classification"] = (
        dataframe["email"].apply(classify_email)
    )

    dataframe.to_csv(
        VALIDATED_FILE,
        index=False,
    )

    total_contacts = len(dataframe)

    valid_emails = int(
        (dataframe["status"] == "Valid").sum()
    )

    invalid_emails = int(
        (dataframe["status"] == "Invalid").sum()
    )

    business_emails = int(
        (
            dataframe["classification"]
            == "Business"
        ).sum()
    )

    personal_emails = int(
        (
            dataframe["classification"]
            == "Personal"
        ).sum()
    )

    return render_template(
        "result.html",
        table=dataframe.to_html(
            index=False,
            classes="data-table",
        ),
        total_contacts=total_contacts,
        valid_emails=valid_emails,
        invalid_emails=invalid_emails,
        business_emails=business_emails,
        personal_emails=personal_emails,
    )


@app.route("/classify")
def classify():
    dataframe = load_validated_contacts()

    if dataframe is None:
        return render_template(
            "classify.html",
            data_available=False,
            total_contacts=0,
            business_emails=0,
            personal_emails=0,
            invalid_emails=0,
            table="",
        )

    total_contacts = len(dataframe)

    business_emails = int(
        (
            dataframe["classification"]
            == "Business"
        ).sum()
    )

    personal_emails = int(
        (
            dataframe["classification"]
            == "Personal"
        ).sum()
    )

    invalid_emails = int(
        (
            dataframe["classification"]
            == "Invalid"
        ).sum()
    )

    return render_template(
        "classify.html",
        data_available=True,
        total_contacts=total_contacts,
        business_emails=business_emails,
        personal_emails=personal_emails,
        invalid_emails=invalid_emails,
        table=dataframe.to_html(
            index=False,
            classes="data-table",
        ),
    )


@app.route("/send")
def send_page():
    dataframe = load_validated_contacts()

    business_count = 0
    personal_count = 0
    total_valid = 0

    if dataframe is not None:
        business_count = int(
            (
                dataframe["classification"]
                == "Business"
            ).sum()
        )

        personal_count = int(
            (
                dataframe["classification"]
                == "Personal"
            ).sum()
        )

        total_valid = int(
            (
                dataframe["status"]
                == "Valid"
            ).sum()
        )

    return render_template(
        "send.html",
        business_count=business_count,
        personal_count=personal_count,
        total_valid=total_valid,
    )


@app.route("/settings")
def settings():
    gmail_configured = bool(
        os.getenv("EMAIL_ADDRESS")
        and os.getenv("EMAIL_PASSWORD")
    )

    return render_template(
        "settings.html",
        gmail_configured=gmail_configured,
        email_service="Gmail SMTP",
        duplicate_removal="Enabled",
        campaign_delay="5 seconds",
        default_subject=(
            "Singing Bowls Export Presentation"
        ),
    )


# -------------------- EMAIL SENDING --------------------

@app.route(
    "/send-emails",
    methods=["POST"],
)
def send_emails():
    if not os.path.exists(VALIDATED_FILE):
        return "Upload and validate a CSV file first."

    try:
        dataframe = pd.read_csv(VALIDATED_FILE)

    except Exception as error:
        return (
            "Unable to read validated contacts: "
            f"{error}"
        )

    subject = request.form.get(
        "subject",
        "Singing Bowls Export Presentation",
    ).strip()

    email_content = request.form.get(
        "email_content",
        "",
    ).strip()

    target_group = request.form.get(
        "target_group",
        "all",
    ).strip().lower()

    attachment_path = PRESENTATION_FILE

    uploaded_attachment = request.files.get(
        "attachment"
    )

    if (
        uploaded_attachment
        and uploaded_attachment.filename != ""
    ):
        if not allowed_attachment(
            uploaded_attachment.filename
        ):
            return (
                "Unsupported attachment format. "
                "Use PDF, PPT, PPTX, DOC or DOCX."
            )

        attachment_filename = secure_filename(
            uploaded_attachment.filename
        )

        attachment_path = os.path.join(
            UPLOAD_FOLDER,
            attachment_filename,
        )

        uploaded_attachment.save(attachment_path)

    sent_count = 0
    failed_count = 0
    skipped_count = 0

    results = []
    report_rows = []

    for index, row in dataframe.iterrows():
        email = str(
            row.get("email", "")
        ).strip()

        name = str(
            row.get("name", "")
        ).strip()

        company = str(
            row.get("company", "")
        ).strip()

        status = str(
            row.get("status", "")
        ).strip()

        classification = str(
            row.get("classification", "")
        ).strip()

        sent_at = datetime.now().strftime(
            "%Y-%m-%d %H:%M:%S"
        )

        should_send = True

        if target_group == "business":
            should_send = (
                classification == "Business"
            )

        elif target_group in {
            "personal",
            "individual",
        }:
            should_send = (
                classification == "Personal"
            )

        if status != "Valid":
            should_send = False
            result_message = (
                "Skipped because the email is invalid."
            )

        elif not should_send:
            result_message = (
                "Skipped because the contact is not "
                "part of the selected target group."
            )

        if not should_send:
            skipped_count += 1
            dataframe.at[
                index,
                "email_sent",
            ] = "Skipped"

            results.append(
                {
                    "email": email,
                    "status": "Skipped",
                    "result": result_message,
                }
            )

            report_rows.append(
                {
                    "name": name,
                    "email": email,
                    "company": company,
                    "status": "Skipped",
                    "message": result_message,
                    "timestamp": sent_at,
                }
            )

            continue

        success, result_message = send_presentation(
            receiver_email=email,
            receiver_name=name,
            subject=subject,
            email_content=email_content,
            attachment_path=attachment_path,
        )

        if success:
            sent_count += 1
            send_status = "Delivered"
            dataframe.at[
                index,
                "email_sent",
            ] = "Delivered"

        else:
            failed_count += 1
            send_status = "Failed"
            dataframe.at[
                index,
                "email_sent",
            ] = "Failed"

        results.append(
            {
                "email": email,
                "status": send_status,
                "result": result_message,
            }
        )

        report_rows.append(
            {
                "name": name,
                "email": email,
                "company": company,
                "status": send_status,
                "message": result_message,
                "timestamp": sent_at,
            }
        )

    dataframe.to_csv(
        VALIDATED_FILE,
        index=False,
    )

    report_dataframe = pd.DataFrame(
        report_rows
    )

    if not report_dataframe.empty:
        if os.path.exists(REPORT_FILE):
            old_report = pd.read_csv(REPORT_FILE)
            old_report = normalize_report_dataframe(
                old_report
            )

            report_dataframe = pd.concat(
                [
                    old_report,
                    report_dataframe,
                ],
                ignore_index=True,
            )

        report_dataframe.to_csv(
            REPORT_FILE,
            index=False,
        )

    return render_template(
        "send_result.html",
        sent_count=sent_count,
        failed_count=failed_count,
        skipped_count=skipped_count,
        results=results,
    )


# -------------------- REPORTS --------------------

@app.route("/reports")
def reports():
    reports_data = []

    if os.path.exists(REPORT_FILE):
        try:
            dataframe = pd.read_csv(REPORT_FILE)
            dataframe = normalize_report_dataframe(
                dataframe
            )

            reports_data = dataframe.to_dict(
                orient="records"
            )

        except Exception:
            reports_data = []

    total = len(reports_data)

    delivered = sum(
        1
        for report in reports_data
        if report.get("status") == "Delivered"
    )

    failed = sum(
        1
        for report in reports_data
        if report.get("status") == "Failed"
    )

    skipped = sum(
        1
        for report in reports_data
        if report.get("status") == "Skipped"
    )

    success_rate = (
        round((delivered / total) * 100)
        if total > 0
        else 0
    )

    return render_template(
        "reports.html",
        reports=reports_data,
        total=total,
        delivered=delivered,
        failed=failed,
        skipped=skipped,
        success_rate=success_rate,
    )


@app.route("/download-report")
def download_report():
    if not os.path.exists(REPORT_FILE):
        return "No campaign report is available."

    return send_file(
        REPORT_FILE,
        as_attachment=True,
        download_name="email_report.csv",
    )


# -------------------- START APPLICATION --------------------

if __name__ == "__main__":
    app.run(debug=True)