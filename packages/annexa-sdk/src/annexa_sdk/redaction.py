import re
from typing import Protocol


class Redactor(Protocol):
    def redact(self, text: str) -> str: ...


def luhn_valid(digits: str) -> bool:
    total = 0
    for index, char in enumerate(reversed(digits)):
        value = int(char)
        if index % 2 == 1:
            value *= 2
            if value > 9:
                value -= 9
        total += value
    return total % 10 == 0


class EmailRedactor:
    _pattern = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")

    def redact(self, text: str) -> str:
        return self._pattern.sub("[EMAIL]", text)


class CreditCardRedactor:
    _pattern = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")

    def redact(self, text: str) -> str:
        def replace(match: re.Match[str]) -> str:
            digits = re.sub(r"\D", "", match.group(0))
            if 13 <= len(digits) <= 19 and luhn_valid(digits):
                return "[CARD]"
            return match.group(0)

        return self._pattern.sub(replace, text)


class IbanRedactor:
    _pattern = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,4})?\b")

    def redact(self, text: str) -> str:
        def replace(match: re.Match[str]) -> str:
            compact = match.group(0).replace(" ", "")
            rearranged = compact[4:] + compact[:4]
            numeric = "".join(str(int(c, 36)) for c in rearranged)
            return "[IBAN]" if int(numeric) % 97 == 1 else match.group(0)

        return self._pattern.sub(replace, text)


class PhoneRedactor:
    _pattern = re.compile(r"(?<![\w+])\+\d{1,3}[ .-]?(?:\(?\d{1,4}\)?[ .-]?){2,5}\d{2,4}\b")

    def redact(self, text: str) -> str:
        return self._pattern.sub("[PHONE]", text)


class PIIPipeline:
    def __init__(self, redactors: list[Redactor]) -> None:
        self.redactors = redactors

    def process(self, text: str) -> str:
        for redactor in self.redactors:
            text = redactor.redact(text)
        return text


def default_pipeline() -> PIIPipeline:
    return PIIPipeline([EmailRedactor(), IbanRedactor(), CreditCardRedactor(), PhoneRedactor()])
