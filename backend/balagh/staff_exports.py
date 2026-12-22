# Shared CSV cell escaping and response construction for downloadable staff exports.
from fastapi import Response


# Escape spreadsheet-formula prefixes in user-controlled exported text.
def safe_csv_cell(value):
    if isinstance(value, str) and (
        value.startswith(("\t", "\r", "\n")) or value.lstrip("\ufeff \t\r\n").startswith(("=", "+", "-", "@"))
    ):
        return "'" + value
    return value


def export_file(data: bytes, media_type: str, name: str) -> Response:
    return Response(data, media_type=media_type, headers={
        "Content-Disposition": f'attachment; filename="{name}"',
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-store",
    })
