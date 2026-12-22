# Issue and validate short-lived private evidence URLs tied to the authorized staff session.
from urllib.parse import urlencode

from fastapi import HTTPException, Request, Response
from itsdangerous import BadSignature

MEDIA_LINK_LIFETIME = 120


# Build an expiring signature for a specific staff session and media path.
def signed_media_path(
    request: Request, path: str, staff_id: int, report_id: int, attachment: str
) -> str:
    signature = request.app.state.media_signer.dumps([staff_id, report_id, attachment])
    return f"{path}?{urlencode({'signature': signature})}"


# Reject expired or mismatched photo access signatures before returning evidence.
def require_media_signature(
    request: Request, signature: str, staff_id: int, report_id: int, attachment: str
) -> None:
    try:
        values = request.app.state.media_signer.loads(signature, max_age=MEDIA_LINK_LIFETIME)
    except BadSignature:
        values = None
    if values != [staff_id, report_id, attachment]:
        raise HTTPException(status_code=403, detail="Refresh the report to open this attachment.")


def private_jpeg(jpeg: bytes) -> Response:
    return Response(jpeg, media_type="image/jpeg", headers={
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    })
