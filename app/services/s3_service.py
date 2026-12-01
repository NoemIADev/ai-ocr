import boto3

# TODO: ajouter des erreurs métier pour objet absent, accès refusé et fichier trop
# volumineux, ainsi qu'une limite de taille pendant la lecture en streaming.
# TODO: récupérer ContentType, ContentLength, ETag et métadonnées pour valider le
# fichier avant OCR et assurer sa traçabilité.

class S3Service:
    def __init__(self, profile: str | None, bucket: str):
        session = boto3.Session(profile_name=profile) if profile else boto3.Session()
        self._client = session.client("s3")
        self._bucket = bucket

    def download(self, s3_key: str) -> bytes:
        # TODO: interdire tout accès hors du périmètre S3 du site associé.
        response = self._client.get_object(Bucket=self._bucket, Key=s3_key)
        return response["Body"].read()
