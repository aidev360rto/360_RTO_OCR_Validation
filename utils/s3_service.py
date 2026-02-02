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