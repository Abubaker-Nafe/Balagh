# Validation for written report locations using a street and a second meaningful place description.
import re

MAX_WRITTEN_LOCATION_LENGTH = 500
LOCATION_QUESTION = (
    "اكتب الشارع ثم الحي أو معلماً قريباً، وبينهما فاصلة، أو أرسل دبوس الموقع."
)
UNCERTAIN_PLACE_NAMES = {
    "لا أعرف",
    "لا اعرف",
    "غير معروف",
    "لا يوجد",
    "unknown",
    "not sure",
}


# Accept a sufficiently distinct street-and-landmark pair; unclear answers need clarification.
def usable_written_location(location: str) -> bool:
    parts = [part.strip() for part in re.split("[,،]", location, maxsplit=1)]
    return (
        len(parts) == 2
        and parts[0].casefold() != parts[1].casefold()
        and all(
            sum(character.isalpha() for character in part) >= 3
            and part.casefold() not in UNCERTAIN_PLACE_NAMES
            for part in parts
        )
    )
