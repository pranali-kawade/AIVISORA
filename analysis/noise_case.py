"""The fixed question set and documentation topic for the Noise case study."""

SITE = "https://www.gonoise.com/"
CALLING_SEARCH = '"NoiseFit Buzz" "Calling Function"'
CALLING_QUESTION = "Can a NoiseFit Buzz make or receive calls when the paired phone is out of Bluetooth range?"
NOISE_QUESTIONS = (
    "Which budget Bluetooth-calling smartwatches in India are worth comparing for Android users?",
    "What should an Indian buyer check before choosing a Bluetooth-calling watch rather than a watch with standalone 4G calling?",
    CALLING_QUESTION,
)

# Reviewed public search results and first-party documentation. These are
# benchmark inputs, independent of whatever sources the answer later cites.
NOISE_BENCHMARK = {
    "Which budget smartwatches with Bluetooth calling are worth comparing in India?": {
        "kind": "search_result",
        "intent": "discovery",
        "url": "https://gadgetsoch.com/best-bluetooth-calling-smartwatches/",
        "origin": "Best Budget Smartwatches with Bluetooth Calling in India",
        "reason": "Test whether Noise appears in a multi-brand category shortlist without being named.",
    },
    "Can I use a Bluetooth calling smartwatch without a phone?": {
        "kind": "published_question",
        "intent": "comparison",
        "url": "https://www.bajajfinserv.in/how-bluetooth-calling-works-in-smartwatch",
        "origin": "Can I use a Bluetooth calling smartwatch without a phone?",
        "reason": "Check how answers distinguish Bluetooth calling from standalone cellular calling.",
    },
    CALLING_QUESTION: {
        "kind": "brand_documentation",
        "intent": "support",
        "url": "https://support.gonoise.com/support/solutions/articles/47001233842-calling-function-noisefit-buzz-smartwatch",
        "origin": "Calling Function - NoiseFit Buzz Smartwatch",
        "reason": "Check whether the answer states the official Bluetooth requirement for this product.",
    },
}
