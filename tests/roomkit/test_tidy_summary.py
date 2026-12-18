"""tidy_summary: the manifest cleans OCR-shaped summaries the way the app does."""

from roomkit.manifest import tidy_summary


def test_aclu_shape_loses_page_number_and_blank_runs():
    raw = ("1 \n \n \n \n \nNOVEMBER 2024 \n \nPolice Departments Shouldn’t Allow Officers to Use \n"
           "AI to\nDraft Police Reports\n\n\n\nSecond paragraph.")
    assert tidy_summary(raw) == (
        "NOVEMBER 2024\n\nPolice Departments Shouldn’t Allow Officers to Use AI to Draft Police Reports"
        "\n\nSecond paragraph."
    )


def test_leading_year_is_kept():
    assert tidy_summary("2024\nAnnual report") == "2024 Annual report"


def test_empty():
    assert tidy_summary("") == ""


def test_inner_whitespace_collapsed():
    assert tidy_summary("a \t  b\r\n\r\n\r\n\r\nc") == "a b\n\nc"
