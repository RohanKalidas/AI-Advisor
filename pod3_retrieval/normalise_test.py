
import unittest

from pod3_retrieval.streamlit_app_query_to_routing import normalize_course_ids


class TestNormalizeCourseIds(unittest.TestCase):

    def test_lowercase_course_id(self):
        self.assertEqual(
            normalize_course_ids("what is cmsc251?"),
            "what is CMSC251?",
        )

    def test_course_id_with_space(self):
        self.assertEqual(
            normalize_course_ids("Can I take cmsc 251?"),
            "Can I take CMSC251?",
        )

    def test_mixed_capitalization(self):
        self.assertEqual(
            normalize_course_ids("Tell me about cMsC216"),
            "Tell me about CMSC216",
        )

    def test_honors_course_id(self):
        self.assertEqual(
            normalize_course_ids("Tell me about math 141h"),
            "Tell me about MATH141H",
        )

    def test_multiple_departments(self):
        self.assertEqual(
            normalize_course_ids("cmsc 250 or MATH241 or stat 400"),
            "CMSC250 or MATH241 or STAT400",
        )

    def test_unrelated_text_unchanged(self):
        question = "What classes cover machine learning?"
        self.assertEqual(
            normalize_course_ids(question),
            question,
        )

    def test_does_not_match_inside_larger_word(self):
        question = "abcCMSC251xyz"
        self.assertEqual(
            normalize_course_ids(question),
            question,
        )


if __name__ == "__main__":    # when this file run directly, run the tests
    unittest.main() # unittest.main() will run all methods that start with "test" in the TestNormalizeCourseIds class
