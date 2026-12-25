"""Names used all over the integration."""

DOMAIN = "lurker"

CONF_PHONES = "phones"

# Seconds without a sign of life until the alarm. Lurker checks in every 30.
SILENCE = 150
# Seconds until the alarm is tried again when no phone could be told.
SAY_AGAIN = 30
