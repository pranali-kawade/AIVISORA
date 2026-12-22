import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from api import main
from crawler.public_fetch import public_destination
from analysis.response_analyzer import analyze_response
from analysis.visibility import compute_visibility
from schemas.models import AIResponse, Citation, SourceType


class AuditTests(unittest.TestCase):
    def setUp(self):
        with main._request_lock:
            main._recent_requests.clear()
        self.client = TestClient(main.app)

    def test_reviewed_benchmark_preserves_question_sources(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as directory, patch.dict(
            "os.environ", {"AEO_RADAR_DB": str(Path(directory) / "test.sqlite3")}
        ):
            draft = self.client.get("/benchmarks/noise").json()
            self.assertEqual(self.client.get("/projects").json(), [])
            provenance = draft["question_sources"]
            self.assertEqual(set(provenance), set(draft["prompts"]))
            self.assertEqual({item["intent"] for item in provenance.values()}, {"discovery", "comparison", "support"})

            saved = self.client.post("/projects", json=draft)
            self.assertEqual(saved.status_code, 201)
            project = self.client.get(f"/projects/{saved.json()['id']}").json()["project"]
            self.assertEqual(project["question_sources"], provenance)

            with patch.object(main, "_selected_providers", return_value=[object()]), patch.object(main, "_audit_event_stream") as stream:
                main._project_audit(project)
                self.assertEqual(stream.call_args.args[0]["question_sources"], provenance)

            draft["prompts"][0] = "A different question?"
            self.assertEqual(self.client.post("/projects", json=draft).status_code, 422)

    def test_sample_audit_route_is_removed(self):
        self.assertEqual(self.client.post("/audits/demo").status_code, 404)

    def test_aerolink_routes_openai_and_claude_with_gateway_credentials(self):
        from collectors.anthropic import AnthropicCollector
        from collectors.openai import OpenAICollector
        from config import load_settings
        from schemas.models import PromptItem

        with patch.dict("os.environ", {
            "AEROLINK_API_KEY": "gateway-key",
            "AEROLINK_OPENAI_MODEL": "openai-test",
            "AEROLINK_ANTHROPIC_MODEL": "claude-test",
            "OPENAI_API_KEY": "direct-key",
        }):
            settings = load_settings()

        prompt = PromptItem(prompt_id="P001", prompt="Which CRM?")
        cases = [
            (OpenAICollector(settings), "openai", "responses", "openai-test",
             "Authorization", "Bearer gateway-key", {"output": [{"type": "message", "content": [{"type": "output_text", "text": "Acme"}]}]},
             SourceType.AEROLINK_OPENAI),
            (AnthropicCollector(settings), "anthropic", "messages", "claude-test",
             "x-api-key", "gateway-key", {"content": [{"type": "text", "text": "Acme"}]},
             SourceType.AEROLINK_ANTHROPIC),
            (OpenAICollector(settings, search=True), "openai", None, settings.openai_search_model,
             "Authorization", "Bearer direct-key", {"choices": [{"message": {"content": "Acme"}}]},
             SourceType.OPENAI_SEARCH),
        ]
        for collector, module, route, model, header, value, body, source in cases:
            with self.subTest(source=source), patch(
                f"collectors.{module}._perform_request", return_value=(200, json.dumps(body))
            ) as request:
                response = collector.collect(prompt)
                self.assertTrue(response.success)
                self.assertEqual(response.source_type, source)
                url, payload, headers, _ = request.call_args.args
                expected_url = f"https://capi.aerolink.lat/v1/{route}" if route else "https://api.openai.com/v1/chat/completions"
                if source == SourceType.AEROLINK_OPENAI:
                    expected_url = "https://cgapi.aerolink.lat/v1/responses"
                    self.assertEqual(payload["input"], prompt.prompt)
                    self.assertEqual(response.answer, "Acme")
                self.assertEqual(url, expected_url)
                self.assertEqual(payload["model"], model)
                self.assertEqual(headers[header], value)

    def test_discovery_keeps_multiple_brands_grounded_in_answers(self):
        from analysis.competitors import CompetitorCandidate, discover_competitors

        responses = [
            AIResponse(prompt_id="a", prompt="Which CRM?", source_type=SourceType.LIVE_OPENAI,
                       answer="HubSpot and Pipedrive are alternatives.", success=True),
            AIResponse(prompt_id="b", prompt="Which CRM?", source_type=SourceType.LIVE_GEMINI,
                       answer="Pipedrive works for small teams.", success=True),
        ]
        candidates = [CompetitorCandidate(name=name) for name in ("HubSpot", "Pipedrive", "Invented", "Acme")]
        with patch("analysis.competitors.generate_structured", return_value=(candidates, None)):
            self.assertEqual(discover_competitors(responses, target="Acme", category="CRM"),
                             ["Pipedrive", "HubSpot"])

    def test_help_page_search_prefers_relevant_first_party_article(self):
        from crawler.help_search import find_help_page

        results = [
            {"url": "https://external.test/offline", "title": "Offline access", "markdown": "# Offline access\nOffline task access and syncing."},
            {"url": "https://help.acme.test/article/offline", "title": "Offline access", "markdown": "# Offline access\nOffline task access and syncing."},
        ]
        with patch("crawler.help_search.public_destination"), patch(
            "crawler.help_search.load_settings", return_value=SimpleNamespace(firecrawl_api_key="test")
        ), patch("crawler.help_search._perform_request", return_value=(200, json.dumps({"data": {"web": results}}))) as search:
            page = find_help_page("https://www.acme.test/", "How does offline task access work?")
        self.assertEqual(page.url, "https://help.acme.test/article/offline")
        self.assertIn("site:acme.test", search.call_args.args[1]["query"])

    def test_transient_server_failure_is_retried_once(self):
        from unittest.mock import Mock
        from agents.nodes import _collect_answer

        provider = Mock()
        transient = SimpleNamespace(success=False, error_message="503 UNAVAILABLE")
        completed = SimpleNamespace(success=True, error_message=None)
        provider.collect.side_effect = [transient, completed]
        self.assertIs(_collect_answer(provider, object()), completed)
        self.assertEqual(provider.collect.call_count, 2)

    def test_sourced_answer_rejects_unknown_passages_and_noise_edit_needs_official_evidence(self):
        from agents.nodes import _noise_page_evidence
        from analysis.noise_case import CALLING_QUESTION
        SUPPORT_URL = "https://support.gonoise.com/support/test-calling"
        from collectors.web_evidence import SourcedAnswer, WebEvidenceCollector, _matching_citations
        from pydantic import HttpUrl
        from schemas.models import PromptItem

        quote = "Bluetooth must be connected to phone to receive calls."
        pages = [{"url": HttpUrl(SUPPORT_URL), "title": "Noise calling", "text": quote, "excerpt": quote}]
        reply = SourcedAnswer.model_validate({
            "answer": "Bluetooth must be connected.",
            "passage_ids": [2],
        })
        self.assertEqual(_matching_citations(reply, pages), [])

        prompt = PromptItem(prompt_id="P003", prompt=CALLING_QUESTION)
        model_answer = SimpleNamespace(
            model_name="test-model", success=True,
            answer=json.dumps({"answer": "Keep the phone connected.", "passage_ids": [1]}),
        )
        collector = WebEvidenceCollector(noise_case=True)
        with patch.object(collector, "_search", return_value=[]), patch(
            "collectors.web_evidence.find_help_document",
            return_value=SimpleNamespace(url=SUPPORT_URL, content=quote),
        ), patch("collectors.web_evidence._responses", return_value=[("test", model_answer)]):
            response = collector.collect(prompt)
        self.assertTrue(response.success)
        self.assertEqual(response.model_name, "test-model")
        self.assertEqual(response.citations[0].excerpt, quote)
        self.assertEqual(_noise_page_evidence({"ai_responses": [response]})["verified_edit"]["url"], SUPPORT_URL)
        response.citations = []
        self.assertNotIn("verified_edit", _noise_page_evidence({"ai_responses": [response]}))

    def test_comparison_excludes_missing_answers_and_different_models(self):
        from api.projects import _comparable_runs, _usable_pairs

        def reply(prompt, model, success=True):
            return {"prompt": prompt, "source_type": "web_evidence", "model_name": model,
                    "answer": "A supported answer." if success else None, "success": success}

        before = {"mode": "evidence", "prompts": [{"prompt": "Same question"}],
                  "ai_responses": [reply("Same question", "A"), reply("Missing next", "A"),
                                   reply("Model changed", "A")]}
        after = {**before, "ai_responses": [reply("Same question", "A"), reply("Missing next", "A", False),
                                           reply("Model changed", "B")]}
        self.assertTrue(_comparable_runs(before, after))
        self.assertFalse(_comparable_runs(before, {**after, "mode": "model"}))
        comparison = _usable_pairs(before, after)
        self.assertEqual(comparison["matched"], 1)
        self.assertEqual((comparison["before_only"], comparison["after_only"]), (2, 1))
        self.assertEqual((comparison["before_usable"], comparison["after_usable"]), (3, 2))

    def test_unconfigured_selected_provider_is_rejected(self):
        settings = SimpleNamespace(openai_configured=False)
        with patch.object(main, "settings", settings):
            result = self.client.post("/audits/stream", json={
                "target_brand": "Acme", "category": "CRM", "use_openai": True,
                "use_gemini": False, "use_anthropic": False,
            })
        self.assertEqual(result.status_code, 400)

    def test_no_prompts_ends_audit_early(self):
        with patch.object(main, "_selected_providers", return_value=[object()]), patch(
            "agents.nodes.generate_prompts", return_value=[]
        ):
            result = self.client.post("/audits/stream", json={"target_brand": "Acme", "category": "CRM"})
        self.assertNotIn("event: collect_ai_responses", result.text)
        self.assertIn('"status": "failed"', result.text)

    def test_metrics_distinguish_mentions_ranks_and_citation_availability(self):
        responses = [
            AIResponse(prompt_id="a", prompt="Which CRM?", source_type=SourceType.DEMO,
                       answer="I do not recommend Acme.", success=True, citations_known=True,
                       citations=[Citation(url="https://source.example")]),
            AIResponse(prompt_id="b", prompt="Which CRM?", source_type=SourceType.DEMO,
                       answer="Beta.", success=True, citations_known=True),
            AIResponse(prompt_id="c", prompt="Which CRM?", source_type=SourceType.DEMO,
                       answer="Beta.", success=True),
        ]
        metrics = compute_visibility([analyze_response(r, target_brand="Acme") for r in responses], target_brand="Acme")
        self.assertEqual(metrics.mention_rate.numerator, 1)
        self.assertEqual(metrics.recommendation_rate.numerator, 0)
        self.assertIsNone(metrics.average_mention_position.value)
        self.assertEqual(metrics.citation_rate.rate, .5)

    def test_website_fetch_rejects_nonpublic_destinations(self):
        for url in ("http://127.0.0.1", "http://[::1]", "file:///path", "http://user@example.com"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                public_destination(url)

    def test_grounded_openai_request_and_citations(self):
        from dataclasses import replace

        from collectors.openai import OpenAICollector
        from config import load_settings
        from schemas.models import PromptItem

        body = json.dumps({"model": "search-version", "choices": [{"message": {
            "content": "1. Acme\n2. Harbor",
            "annotations": [{"type": "url_citation", "url_citation": {
                "url": "https://acme.example/research", "title": "Research",
                "start_index": 3, "end_index": 7,
            }}],
        }}]})
        collector = OpenAICollector(
            settings=replace(load_settings(), openai_api_key="unused-fixture-key"),
            search=True, country="IN",
        )
        with patch("collectors.openai._perform_request", return_value=(200, body)) as send:
            response = collector.collect(PromptItem(prompt_id="test", prompt="Which CRM?"))
        payload = send.call_args.args[1]
        self.assertEqual(payload["web_search_options"]["user_location"]["approximate"]["country"], "IN")
        self.assertEqual(response.source_type, SourceType.OPENAI_SEARCH)
        self.assertEqual(response.model_name, "search-version")
        self.assertTrue(response.citations_known)
        self.assertEqual(response.citations[0].end_index, 7)
        self.assertIn("\n", response.answer)

    def test_saved_audit_history_changes_and_scheduler_claim(self):
        from datetime import timedelta
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from api import projects

        with TemporaryDirectory() as directory, patch.dict(
            "os.environ", {"AEO_RADAR_DB": str(Path(directory) / "test.sqlite3")}
        ):
            req = {
                "name": "CRM audit", "audit": {"target_brand": "Acme", "category": "CRM"},
                "prompts": ["Which CRM works for small teams?"], "weekly": True,
            }
            saved = self.client.post("/projects", json=req)
            self.assertEqual(saved.status_code, 201)
            project_id = saved.json()["id"]
            base = f"/projects/{project_id}"
            self.assertIsNotNone(saved.json()["next_run"])
            provider = SimpleNamespace(collect=lambda p: AIResponse(
                prompt_id=p.prompt_id, prompt=p.prompt, source_type=SourceType.LIVE_OPENAI,
                model_name="fixture", answer="Acme is a good choice.", success=True,
            ))
            with patch.object(main, "_selected_providers", return_value=[provider]), patch(
                "agents.nodes.discover_competitors", return_value=[],
            ), patch(
                "agents.nodes.generate_gap_reasoning", side_effect=lambda report, **kwargs: report,
            ):
                self.assertIn('"status": "completed"', self.client.post(base + "/runs").text)
                self.assertEqual(self.client.post(base + "/changes", json={"action": "Integration page", "note": "Added requirements"}).status_code, 201)
                self.assertIn('"status": "completed"', self.client.post(base + "/runs").text)
            detail = self.client.get(base).json()
            self.assertEqual(len(detail["runs"]), 2)
            self.assertEqual(detail["comparison"]["discovery_mention_delta"], 0)
            self.assertEqual(detail["comparison"]["followed_change"]["action"], "Integration page")
            self.assertEqual(len(detail["changes"]), 1)
            self.assertEqual(detail["result"]["mode"], "model")
            later = projects.now() + timedelta(days=8)
            with patch.object(projects, "now", return_value=later):
                self.assertEqual(projects.claim_due_project()["id"], project_id)
                self.assertIsNone(projects.claim_due_project())

    def test_edited_saved_prompt_does_not_use_old_baseline(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as directory, patch.dict(
            "os.environ", {"AEO_RADAR_DB": str(Path(directory) / "test.sqlite3")}
        ):
            req = {"name": "Acme", "audit": {"target_brand": "Acme", "category": "CRM"},
                   "prompts": ["Which CRM works for a small team?"]}
            project_id = self.client.post("/projects", json=req).json()["id"]
            base = f"/projects/{project_id}"
            provider = SimpleNamespace(collect=lambda p: AIResponse(
                prompt_id=p.prompt_id, prompt=p.prompt, source_type=SourceType.LIVE_OPENAI,
                model_name="fixture", answer="Acme is a good choice.", success=True,
            ))
            with patch.object(main, "_selected_providers", return_value=[provider]), patch(
                "agents.nodes.discover_competitors", return_value=[],
            ), patch(
                "agents.nodes.generate_gap_reasoning", side_effect=lambda report, **kwargs: report,
            ):
                self.client.post(base + "/runs")
                self.assertEqual(self.client.put(base, json={**req, "prompts": ["Does Acme support SSO?"]}).status_code, 200)
                self.client.post(base + "/runs")
            detail = self.client.get(base).json()
            self.assertIsNone(detail["comparison"])
            self.assertEqual(detail["result"]["branded_prompt_ids"], ["P001"])


    def test_optional_api_auth_and_request_limit(self):
        with patch.dict("os.environ", {"AEO_RADAR_ACCESS_TOKEN": "fixture", "AEO_RADAR_REQUESTS_PER_MINUTE": "1"}):
            self.assertEqual(self.client.get("/providers").status_code, 401)
            headers = {"Authorization": "Bearer fixture"}
            self.assertEqual(self.client.get("/providers", headers=headers).status_code, 200)
            self.assertEqual(self.client.post("/audits/stream", headers=headers).status_code, 422)
            self.assertEqual(self.client.post("/audits/stream", headers=headers).status_code, 429)


    def test_structured_generation_falls_back_after_invalid_json(self):
        from collectors.failover import generate_structured
        from schemas.models import PromptItem

        results = [
            ("first", SimpleNamespace(success=True, answer="This is prose.")),
            ("second", SimpleNamespace(success=True, answer='{"prompt_id":"a","prompt":"Which CRM?"}')),
        ]
        with patch("collectors.failover._responses", return_value=iter(results)):
            response, error = generate_structured("fixture", model=PromptItem)
        self.assertIsNone(error)
        self.assertEqual(response.prompt, "Which CRM?")
