import logging

import boto3

from ocr.models.file import File

logger = logging.getLogger("ocr.services.s3")


class S3Service:
    def __init__(self, profile: str, bucket: str):
        session = boto3.Session(profile_name=profile)
        self._client = session.client("s3")
        self._bucket = bucket

    @classmethod
    def from_file(cls, file: File) -> "S3Service":
        """Build an S3Service using the website config attached to the file."""
        website = file.website
        return cls(profile=website.s3_profile, bucket=website.s3_bucket)

    def download(self, s3_key: str) -> bytes:
        logger.info(
            "[S3Service.download] Données reçues : bucket=%s, s3_key=%s",
            self._bucket,
            s3_key,
        )
        logger.info("[S3Service.download] Appel de S3 get_object()")
        try:
            response = self._client.get_object(Bucket=self._bucket, Key=s3_key)
            content = response["Body"].read()
        except Exception as exc:
            logger.exception(
                "[ERROR][S3Service.download] Échec du téléchargement : bucket=%s, s3_key=%s, erreur=%s",
                self._bucket,
                s3_key,
                exc,
            )
            raise
        content_type = response.get("ContentType", "inconnu")
        logger.info(
            "[S3Service.download] Fichier téléchargé : s3_key=%s, type=%s, taille=%s octets",
            s3_key,
            content_type,
            len(content),
        )
        logger.info(
            "[S3Service.download] Valeur renvoyée à review() : contenu binaire de %s octets",
            len(content),
        )
        return content
