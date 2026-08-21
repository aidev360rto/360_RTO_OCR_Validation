import boto3
import os
import logging
import mimetypes
import imghdr
from botocore.exceptions import NoCredentialsError, ClientError

logger = logging.getLogger(__name__)

def get_presigned_url(object_name, expires_in=3600):
    """
    Generate a PRE-SIGNED URL for an existing S3 object
    """
    access_key = os.getenv('AWS_ACCESS_KEY_ID')
    secret_key = os.getenv('AWS_SECRET_ACCESS_KEY')
    region = os.getenv('AWS_REGION')
    bucket = os.getenv('AWS_S3_BUCKET_NAME')

    if not all([access_key, secret_key, bucket]):
        logger.error("AWS credentials or bucket name missing.")
        return None

    s3_client = boto3.client(
        's3',
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name=region
    )

    try:
        presigned_url = s3_client.generate_presigned_url(
            'get_object',
            Params={
                'Bucket': bucket,
                'Key': object_name,
                'ResponseContentDisposition': 'inline'
            },
            ExpiresIn=expires_in
        )
        return presigned_url
    except ClientError as e:
        logger.error(f"Error generating presigned URL: {e}")
        return None
    except Exception as e:
        logger.error(f"Unexpected error: {e}")
        return None

def upload_file_to_s3(file_path, bucket_name=None, object_name=None, expires_in=3600):
    """
    Upload file to S3 and return a PRE-SIGNED URL
    """

    access_key = os.getenv('AWS_ACCESS_KEY_ID')
    secret_key = os.getenv('AWS_SECRET_ACCESS_KEY')
    region = os.getenv('AWS_REGION')
    bucket = bucket_name or os.getenv('AWS_S3_BUCKET_NAME')

    if not all([access_key, secret_key, bucket]):
        logger.error("AWS credentials or bucket name missing.")
        return None

    if object_name is None:
        object_name = os.path.basename(file_path)

    object_name = f"uploads/{object_name}"

    s3_client = boto3.client(
        's3',
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name=region
    )

    try:
        content_type, _ = mimetypes.guess_type(file_path)
        if not content_type:
            with open(file_path, 'rb') as f:
                img_type = imghdr.what(f)
                if img_type:
                    content_type = f'image/{img_type}'
                else:
                    content_type = 'application/octet-stream'

        # Upload file
        s3_client.upload_file(
            file_path,
            bucket,
            object_name,
            ExtraArgs={
                'ContentType': content_type,
                'ACL': 'private'
            }
        )

        # Generate pre-signed URL (signedRequest)
        presigned_url = s3_client.generate_presigned_url(
            'get_object',
            Params={
                'Bucket': bucket,
                'Key': object_name,
                'ResponseContentDisposition': 'inline',
                'ResponseContentType': content_type
            },
            ExpiresIn=expires_in
        )

        # Construct clean S3 URL (url)
        clean_url = f"https://{bucket}.s3.amazonaws.com/{object_name}"

        logger.info(f"File uploaded successfully. Clean URL: {presigned_url}")
        
        return {
            "signedRequest": presigned_url,
            "url": clean_url
        }

    except FileNotFoundError:
        logger.error(f"File not found: {file_path}")
    except NoCredentialsError:
        logger.error("AWS credentials not available")
    except ClientError as e:
        logger.error(f"S3 client error: {e}")
    except Exception as e:
        logger.error(f"Unexpected error: {e}")

    return None


# ---------------------------------------------------------
# Key-addressed helpers
#
# `upload_file_to_s3` above always prefixes "uploads/" and returns URLs. The
# auto-rectification feature needs to control the key itself so it can fetch the
# same object back later, hence these three.
# ---------------------------------------------------------

def _s3_client():
    """Return a configured S3 client, or None when AWS is not set up."""
    access_key = os.getenv('AWS_ACCESS_KEY_ID')
    secret_key = os.getenv('AWS_SECRET_ACCESS_KEY')
    bucket = os.getenv('AWS_S3_BUCKET_NAME')

    if not all([access_key, secret_key, bucket]):
        return None

    return boto3.client(
        's3',
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name=os.getenv('AWS_REGION'),
    )


def s3_is_configured():
    return _s3_client() is not None


def upload_file_to_key(file_path, object_key, content_type=None):
    """
    Upload a local file to an exact S3 key.

    Returns the key on success, None on failure. Callers are expected to fall
    back to local storage rather than treat None as fatal.
    """
    client = _s3_client()
    if client is None:
        logger.warning("S3 not configured; cannot upload %s", object_key)
        return None

    if not content_type:
        content_type, _ = mimetypes.guess_type(file_path)
    content_type = content_type or 'application/octet-stream'

    try:
        client.upload_file(
            file_path,
            os.getenv('AWS_S3_BUCKET_NAME'),
            object_key,
            ExtraArgs={'ContentType': content_type, 'ACL': 'private'},
        )
        logger.info("Uploaded %s to s3://%s", file_path, object_key)
        return object_key
    except (ClientError, NoCredentialsError, FileNotFoundError) as e:
        logger.error("S3 upload failed for %s: %s", object_key, e)
    except Exception as e:
        logger.error("Unexpected S3 upload error for %s: %s", object_key, e)
    return None


def download_key_to_path(object_key, destination_path):
    """Download an S3 object to a local path. Returns the path, or None."""
    client = _s3_client()
    if client is None:
        logger.warning("S3 not configured; cannot download %s", object_key)
        return None

    try:
        directory = os.path.dirname(os.path.abspath(destination_path))
        if directory:
            os.makedirs(directory, exist_ok=True)
        client.download_file(os.getenv('AWS_S3_BUCKET_NAME'), object_key, destination_path)
        return destination_path
    except (ClientError, NoCredentialsError) as e:
        logger.error("S3 download failed for %s: %s", object_key, e)
    except Exception as e:
        logger.error("Unexpected S3 download error for %s: %s", object_key, e)
    return None


def get_download_url(object_key, filename=None, expires_in=86400):
    """
    Presigned URL that makes the browser download rather than display the object.

    `get_presigned_url` above forces `inline`, which is right for logos but wrong
    for a .docx deliverable.
    """
    client = _s3_client()
    if client is None:
        return None

    disposition = 'attachment'
    if filename:
        disposition = f'attachment; filename="{filename}"'

    try:
        return client.generate_presigned_url(
            'get_object',
            Params={
                'Bucket': os.getenv('AWS_S3_BUCKET_NAME'),
                'Key': object_key,
                'ResponseContentDisposition': disposition,
            },
            ExpiresIn=expires_in,
        )
    except Exception as e:
        logger.error("Error generating download URL for %s: %s", object_key, e)
        return None
