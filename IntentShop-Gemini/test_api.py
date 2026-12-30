"""Offline tests. All provider calls are blocked or replaced by fixtures."""
import csv
import json
from itertools import product
from pathlib import Path
import unittest
from unittest.mock import patch

import httpx

import provider
from app import Search, app, local_parse, recommend, tokens

TEXT = "Laptop lập trình, RAM 16 GB, GPU rời 6 GB, tối đa 20 triệu cả máy và chuột."
QUERY = dict(confirmed=True, amount_vnd=20000000, budget_op="lte", budget_scope="basket",
             mouse=True, discrete=True, ram_gb=16, vram_gb=6, purposes=["lập trình"])


class TestDemo(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url="http://localhost")
        self.addAsyncCleanup(self.http.aclose)
        self.enterContext(patch.object(provider, "MODE","local"))
        self.enterContext(patch.object(provider, "KEY",""))
        self.network = self.enterContext(patch.object(httpx.Client, "post", side_effect=AssertionError("Outbound blocked")))
        provider.catalog_vectors.cache_clear()

    def live_fixture(self):
        provider.MODE = "gemini"
        provider.KEY = "offline-placeholder"

    async def intent(self, text):
        return await self.http.post("/api/v1/ai/intent",json={"text":text})

    async def results(self, **change):
        return await self.http.post("/api/v1/ai/recommendations",json=QUERY|change)

    async def test_web_and_openapi(self):
        self.assertIn("IntentShop",(await self.http.get("/")).text)
        schema=(await self.http.get("/openapi.json")).json()
        self.assertIn("/api/v1/ai/intent",schema["paths"])
        for path in ("/api/v1/ai/intent","/api/v1/ai/recommendations"):
            error=schema["paths"][path]["post"]["responses"]["422"]
            self.assertEqual(error["content"]["application/json"]["schema"]["$ref"],
                             "#/components/schemas/ErrorEnvelope")
        static=json.loads(Path(__file__).with_name("openapi.json").read_text(encoding="utf-8"))
        self.assertEqual(static,schema)

    async def test_success_contracts(self):
        schema = app.openapi()
        for path, method, model in (
            ("health/ready", "get", "Readiness"),
            ("ai/intent", "post", "IntentResponse"),
            ("ai/recommendations", "post", "Recommendations"),
        ):
            ok = schema["paths"]["/api/v1/" + path][method]["responses"]["200"]
            self.assertEqual(ok["content"]["application/json"]["schema"],
                             {"$ref": "#/components/schemas/" + model})
        ready = (await self.http.get("/api/v1/health/ready")).json()
        self.assertIsNone(ready["config_warning"])
        self.assertIs(ready["provider_checked"], False)
        item = (await self.results(mouse=False, amount_vnd=None, budget_op="none")).json()["items"][0]
        self.assertIsNone(item["mouse"])
        self.assertIsNone(item["budget_left_vnd"])

    async def test_explicit_confirmation_and_scope(self):
        for value in (1, 1.0, "true", None):
            with self.subTest(value=value):
                response = await self.results(confirmed=value)
                self.assertEqual(response.status_code, 422)
                self.assertIn(["body", "confirmed"], response.json()["error"]["fields"])
        response = await self.http.post("/api/v1/ai/recommendations",
                                        json={k:v for k,v in QUERY.items() if k != "budget_scope"})
        self.assertEqual(response.status_code, 422)

    async def test_vnd_grouping_and_boundaries(self):
        for original, amount in (("290.000đ", 290000), ("290 000 đồng", 290000),
                                 ("19.500 triệu", 19500000), ("19.500.000 VND", 19500000),
                                 ("10.000.000.000đ", 10000000000)):
            with self.subTest(original=original):
                result = (await self.intent("Tối đa " + original)).json()["intent"]
                self.assertEqual((result["budget_op"], result["amount_vnd"]), ("lte", amount))

    async def test_preferences_are_not_minimums(self):
        for text in ("Ưu tiên RAM 16 GB", "Không cần RAM 16 GB", "Không cần GPU rời 6 GB",
                     "Ưu tiên GPU rời 6 GB", "Không cần chuột", "Không chấp nhận chuột"):
            with self.subTest(text=text):
                intent = (await self.intent(text)).json()["intent"]
                self.assertFalse(intent["mouse"] or intent["discrete"])
                self.assertIsNone(intent["vram_gb"])
                self.assertIsNone(intent["ram_gb"])
        mixed = (await self.intent("Ưu tiên RAM 16 GB, cần GPU rời 6 GB")).json()["intent"]
        self.assertIsNone(mixed["ram_gb"])
        self.assertTrue(mixed["discrete"])
        self.assertEqual(mixed["vram_gb"], 6)

    async def test_explicit_gpu_exclusion(self):
        for phrase, excluded in (("Không cần GPU rời", False), ("Không chấp nhận GPU rời", True)):
            intent = (await self.intent(phrase + ", RAM 16 GB, tối đa 20 triệu riêng máy")).json()["intent"]
            self.assertFalse(intent["discrete"])
            self.assertIs(intent["exclude_discrete"], excluded)
            selected = {k:v for k,v in intent.items() if k not in ("evidence", "clarification")}
            rows = (await self.results(**selected)).json()["items"]
            self.assertEqual([r["sku"] for r in rows], ["L08","L01"] if excluded else ["L08","L01","L02"])
        self.assertEqual((await self.results(exclude_discrete=True)).status_code, 422)

    async def test_provider_cannot_reverse_explicit_conditions(self):
        self.live_fixture()
        for text, changes in (
            (TEXT, {"ram_gb":6, "vram_gb":16}),
            (TEXT, {"budget_scope":"laptop"}),
            (TEXT, {"mouse":False}),
            (TEXT, {"purposes":["lập trình", "học AI"]}),
            ("RAM 16 GB", {"vram_gb":16}),
            ("GPU rời 6 GB", {"ram_gb":6}),
            ("RAM 16 GB, GPU rời", {"vram_gb":16}),
            ("RAM 16 GB GPU rời", {"vram_gb":16}),
            ("GPU rời 6 GB, RAM chưa rõ", {"ram_gb":6}),
            ("GPU rời 6 GB RAM chưa rõ", {"ram_gb":6}),
            ("GPU rời có ít nhất 6 GB VRAM", {"vram_gb":None}),
            ("Ưu tiên máy nặng tối đa 1,5 kg", {"weight_g":1500}),
            ("Tối đa 20 triệu kèm chuột", {"budget_scope":"laptop"}),
            ("Không cần GPU rời", {"discrete":True}),
            ("Ưu tiên RAM 16 GB", {"ram_gb":16}),
            ("Máy khoảng 20 triệu", {"budget_op":"lte"}),
            ("Không quá 1,5 kg", {"weight_g":None}),
        ):
            with self.subTest(text=text, changes=changes):
                base = local_parse(text).model_dump()
                with patch.object(provider, "extract", return_value=json.dumps(base | changes)):
                    answer = (await self.intent(text)).json()
                self.assertEqual(answer["warning"], "INVALID_OR_UNGROUNDED")
                self.assertEqual(answer["intent"], base)

    async def test_provider_can_use_capacity_before_component(self):
        self.live_fixture()
        text = "Cần 16 GB RAM, GPU rời với 6 GB VRAM"
        intent = local_parse(text).model_dump() | {"ram_gb":16, "vram_gb":6}
        with patch.object(provider, "extract", return_value=json.dumps(intent)):
            answer = (await self.intent(text)).json()
        self.assertIsNone(answer["warning"])
        self.assertEqual(answer["intent"], intent)

    async def test_student_gpu_and_accessory_wording(self):
        opening = "Mình là sinh viên CNTT, cần laptop khoảng 20 triệu để lập trình, học AI và chơi game nhẹ."
        estimate = (await self.intent(opening)).json()["intent"]
        self.assertEqual(estimate["purposes"], ["lập trình", "học AI", "chơi game nhẹ"])
        self.assertEqual((estimate["budget_op"], estimate["amount_vnd"]), ("approx", 20000000))
        self.assertIsNone(estimate["ram_gb"])
        self.assertIsNone(estimate["vram_gb"])
        turn = "Chạy trên máy, cần GPU rời có ít nhất 6 GB VRAM."
        gpu = (await self.intent(turn)).json()["intent"]
        self.assertEqual((gpu["discrete"], gpu["vram_gb"]), (True, 6))
        text = "Tối đa 20 triệu cho cả máy và phụ kiện, cần chuột, RAM 16 GB. " + turn
        intent = (await self.intent(text)).json()["intent"]
        self.assertEqual((intent["budget_scope"], intent["mouse"]), ("basket", True))
        result = (await self.results(**{k:v for k,v in intent.items()
                                        if k not in ("evidence", "clarification")})).json()
        self.assertEqual([(r["sku"], r["mouse"]["sku"], r["total_vnd"]) for r in result["items"]],
                         [("L02", "A01", 19780000)])

    async def test_soft_weight_and_optional_gpu(self):
        for prefix in ("Ưu tiên", "Không cần"):
            choice = (await self.intent(prefix + " máy nặng tối đa 1,5 kg, RAM 16 GB")).json()["intent"]
            self.assertEqual((choice["weight_g"], choice["ram_gb"]), (None, 16))
            self.assertEqual(bool(choice["clarification"]), prefix == "Ưu tiên")
            gpu = (await self.intent(prefix + " GPU rời có ít nhất 6 GB VRAM")).json()["intent"]
            self.assertEqual((gpu["discrete"], gpu["vram_gb"]), (False, None))
        required = (await self.intent("Ưu tiên máy nhẹ, nặng tối đa 1,5 kg")).json()["intent"]
        self.assertEqual(required["weight_g"], 1500)

    async def test_explicit_scope_and_gpu_alias(self):
        text = "Tối đa 20 triệu riêng laptop, card đồ họa rời 6 GB và chuột"
        parsed = (await self.intent(text)).json()["intent"]
        self.assertEqual((parsed["budget_scope"], parsed["vram_gb"]), ("laptop", 6))
        self.assertIs(parsed["discrete"], True)
        self.live_fixture()
        with patch.object(provider, "extract", return_value=json.dumps(parsed)):
            self.assertEqual((await self.intent(text)).json()["mode"], "gemini")
        with patch.object(provider, "similarity") as similarity:
            for change in ({"amount_vnd":19700000}, {"purposes":[]}):
                self.assertEqual((await self.results(**change)).json()["mode"], "filters")
            similarity.assert_not_called()

    async def test_missing_required_capacity(self):
        from app import MACHINES
        for field in ("ram_gb", "vram_gb"):
            with self.subTest(field=field), patch.dict(next(r for r in MACHINES if r["sku"]=="L02"),
                                                       {field:None}):
                self.assertEqual((await self.results()).json()["items"], [])
                item = (await self.results(**{field:None})).json()["items"][0]
                self.assertNotIn("None", str(item["facts"]))
                self.assertIn("Chưa rõ", str(item["facts"]))

    async def test_amount(self):
        for text, expected in (("tối đa 19,5 triệu",19500000),("dưới 20tr",20000000),("20.000.000đ",20000000)):
            self.assertEqual((await self.intent(text)).json()["intent"]["amount_vnd"],expected)

    async def test_approx(self):
        data = (await self.intent("Máy khoảng 20 triệu")).json()
        self.assertEqual(data["intent"]["budget_op"],"approx")
        self.assertTrue(data["question"])
        self.assertEqual((await self.results(budget_op="approx")).status_code,422)

    async def test_no_implicit_confirmation(self):
        invalid=await self.results(confirmed=False)
        self.assertEqual(invalid.status_code,422)
        self.assertEqual(invalid.json()["error"]["code"],"CHECK_INPUT")
        self.assertFalse(invalid.json()["error"]["retryable"])
        self.assertEqual((await self.intent("   ")).status_code,422)
        self.assertEqual((await self.results(price_vnd=123)).status_code,422)

    async def test_main_flow(self):
        data = (await self.intent(TEXT)).json()["intent"]
        inputs = {k:v for k,v in data.items() if k not in ("evidence","clarification")}
        res = (await self.results(**inputs)).json()
        self.assertEqual(res["mode"],"keyword")
        self.assertEqual([(r["sku"],r["mouse"]["sku"],r["total_vnd"]) for r in res["items"]],
                         [("L02","A01",19780000)])
        self.network.assert_not_called()

    async def test_keyword_normalization_and_tie_order(self):
        self.assertEqual(tokens("Lập trình, lập trình đồ-họa AI"),
                         {"lap", "trinh", "do", "hoa", "ai"})
        broad = dict(amount_vnd=None, budget_op="none", budget_scope="laptop", mouse=False,
                     discrete=False, exclude_discrete=False, ram_gb=None, vram_gb=None, weight_g=None)
        no_hit = (await self.results(**broad, purposes=["xylophone unmatched"])).json()
        self.assertEqual(no_hit["mode"], "keyword")
        self.assertEqual([r["sku"] for r in no_hit["items"]], ["L01", "L02", "L03"])
        unranked = (await self.results(**broad, purposes=[])).json()
        self.assertEqual(unranked["mode"], "filters")
        self.assertEqual([r["sku"] for r in unranked["items"]], ["L06", "L08", "L01"])

    async def test_keyword_and_filter_use_same_eligible_candidates(self):
        common = dict(amount_vnd=20000000, budget_op="lte", budget_scope="laptop",
                      vram_gb=6, discrete=True, mouse=False)
        filters = (await self.results(**common, purposes=[])).json()
        keyword = (await self.results(**common, purposes=["lập trình"])).json()
        self.assertEqual(filters["mode"], "filters")
        self.assertEqual(keyword["mode"], "keyword")
        self.assertEqual([r["sku"] for r in filters["items"]], ["L02"])
        self.assertEqual([r["sku"] for r in keyword["items"]], ["L02"])

    async def test_no_solution(self):
        for kw in ({"amount_vnd":19700000},{"ram_gb":64},{"weight_g":1400}):
            self.assertEqual((await self.results(**kw)).json()["items"],[])

    async def test_price_boundary(self):
        self.assertEqual((await self.results(amount_vnd=19780000,budget_op="lt")).json()["items"],[])
        self.assertEqual(len((await self.results(amount_vnd=19780000)).json()["items"]),1)

    async def test_under_vs_at_most_boundary(self):
        filters=dict(amount_vnd=20000000,budget_scope="laptop",ram_gb=32,
                     vram_gb=None,discrete=False,mouse=False,purposes=[])
        under=(await self.results(budget_op="lt",**filters)).json()["items"]
        at_most=(await self.results(budget_op="lte",**filters)).json()["items"]
        self.assertEqual(under,[])
        self.assertEqual([row["sku"] for row in at_most],["L03"])

    def test_filter_matrix_against_fixture(self):
        # Independent eligibility sets and cheapest compatible mice for Appendix C.
        with Path(__file__).with_name("catalog.csv").open(encoding="utf-8-sig", newline="") as f:
            prices = {r["sku"]: int(r["price_vnd"]) for r in csv.DictReader(f)}
        mice = {"L01":"A01", "L02":"A01", "L03":"A02", "L04":"A01", "L06":"A02", "L08":"A01"}
        by_ram = {None:set(mice), 16:set(mice) - {"L06"}, 32:{"L03", "L04"}}
        by_weight = {None:set(mice), 1500:{"L01", "L06"}}
        by_gpu = {"any":set(mice), "discrete6":{"L02", "L04"}, "integrated":{"L01", "L06", "L08"}}
        limits = (19700000, 19780000, 20000000, 23000000)
        cases = product((False, True), ("laptop", "basket"), ("lt", "lte"), limits, by_ram, by_weight, by_gpu)
        for mouse, scope, op, limit, ram, weight, gpu in cases:
            filters = Search(confirmed=True, mouse=mouse, budget_scope=scope, budget_op=op,
                             amount_vnd=limit, ram_gb=ram, weight_g=weight, discrete=gpu=="discrete6",
                             vram_gb=6 if gpu=="discrete6" else None, exclude_discrete=gpu=="integrated")
            with self.subTest(filters=filters):
                expected = []
                for sku in by_ram[ram] & by_weight[weight] & by_gpu[gpu]:
                    accessory = mice[sku] if mouse else None
                    total = prices[sku] + (prices[accessory] if accessory else 0)
                    left = limit - (prices[sku] if scope == "laptop" else total)
                    if left > 0 or (left == 0 and op == "lte"):
                        expected.append((total, sku, accessory, left))
                result = recommend(filters)
                self.assertEqual(result["mode"], "filters")
                actual = [(r["total_vnd"], r["sku"], (r["mouse"] or {}).get("sku"), r["budget_left_vnd"])
                          for r in result["items"]]
                self.assertEqual(actual, sorted(expected)[:3])

    async def test_missing_weight(self):
        rows = (await self.results(ram_gb=16,vram_gb=None,discrete=False,mouse=False,weight_g=1500)).json()["items"]
        self.assertEqual([r["sku"] for r in rows],["L01"])

    async def test_missing_key(self):
        provider.MODE="gemini"
        self.assertEqual((await self.intent(TEXT)).json()["warning"],"MISSING_KEY")
        self.network.assert_not_called()

    async def test_structured_output(self):
        self.live_fixture()
        sample=local_parse(TEXT).model_dump_json()
        answer={"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":"skip","thought":True},{"text":sample}]}}]}
        with patch.object(provider,"send",return_value=answer) as send:
            result=(await self.intent(TEXT)).json()
            self.assertEqual(result["mode"],"gemini")
            endpoint,payload=send.call_args.args
            self.assertEqual(endpoint,provider.TEXT_MODEL + ":generateContent")
            self.assertEqual(payload["generationConfig"]["responseMimeType"],"application/json")
            schema=payload["generationConfig"]["responseJsonSchema"]
            self.assertEqual(set(schema["required"]),set(schema["properties"]))
            self.assertEqual(schema["additionalProperties"],False)

    async def test_invalid_or_invented(self):
        self.live_fixture()
        base=local_parse(TEXT).model_dump()
        for bad in ("{",json.dumps(base|{"amount_vnd":22000000}),json.dumps(base|{"evidence":["invented"]})):
            with patch.object(provider,"extract",return_value=bad):
                d=(await self.intent(TEXT)).json()
                self.assertEqual(d["mode"],"local")
                self.assertEqual(d["intent"]["amount_vnd"],20000000)

    async def test_timeout_refusal_and_quota(self):
        self.live_fixture()
        self.network.side_effect=httpx.ReadTimeout("test")
        self.assertEqual((await self.intent(TEXT)).json()["warning"],"TIMEOUT")
        self.network.side_effect=None
        self.network.return_value=httpx.Response(429)
        self.assertEqual((await self.results()).json()["mode"],"keyword")
        self.assertEqual((await self.intent(TEXT)).json()["warning"],"UPSTREAM_429")
        self.network.return_value=httpx.Response(200,json={"promptFeedback":{"blockReason":"SAFETY"}})
        self.assertEqual((await self.intent(TEXT)).json()["warning"],"REFUSAL")

    async def test_vectors_and_cache(self):
        self.live_fixture()
        def fake(path,payload):
            self.assertEqual(path,provider.VECTOR_MODEL+":batchEmbedContents")
            return {"embeddings":[{"values":[1.0,float(i)]} for i in range(len(payload["requests"]))]}
        with patch.object(provider,"send",side_effect=fake) as call:
            for _ in range(2):
                data=(await self.results()).json()
                self.assertEqual(data["mode"],"hybrid")
                self.assertEqual([r["sku"] for r in data["items"]],["L02"])
            self.assertEqual(call.call_count,3)
            doc,query = [c.args[1]["requests"][0] for c in call.call_args_list[:2]]
            self.assertEqual(doc["model"],"models/"+provider.VECTOR_MODEL)
            self.assertTrue(doc["content"]["parts"][0]["text"].startswith("title: none | text: "))
            self.assertTrue(query["content"]["parts"][0]["text"].startswith("task: search result | query: "))

    async def test_embeddings_only_receive_eligible_candidates(self):
        self.live_fixture()
        with patch.object(provider,"similarity",return_value=[0.9]) as similarity:
            result=await self.results()
            self.assertEqual([row["sku"] for row in result.json()["items"]],["L02"])
            docs=similarity.call_args.args[1]
            self.assertEqual(len(docs),1)
            self.assertIn("Sao Mai 15",docs[0])
            self.assertNotIn("Đồi Gió 14",str(docs))

    async def test_dimension_fallback(self):
        self.live_fixture()
        with patch.object(provider, "vectors", side_effect=[((1,2),)*6, ((1,2,3),)]):
            data=(await self.results()).json()
            self.assertEqual(data["mode"],"keyword")
            self.assertEqual(data["warning"],"VECTOR_DIMENSION")
            self.assertEqual(data["items"][0]["sku"],"L02")


    async def test_private_header_and_url(self):
        self.live_fixture()
        self.network.side_effect=None
        self.network.return_value=httpx.Response(200,json={"candidates":[{"finishReason":"STOP",
            "content":{"parts":[{"text":local_parse(TEXT).model_dump_json()}]}}]})
        d=await self.intent(TEXT)
        self.assertEqual(d.json()["mode"],"gemini")
        args,kwargs=self.network.call_args
        self.assertEqual(args[0],"https://generativelanguage.googleapis.com/v1beta/models/"+provider.TEXT_MODEL+":generateContent")
        self.assertEqual(kwargs["headers"],{"x-goog-api-key":provider.KEY})
        self.assertNotIn(provider.KEY,args[0]+str(kwargs["json"])+d.text)

    async def test_embedding_response_validation(self):
        self.live_fixture()
        for broken in [[],[{"values":[]}],[{"values":[0.,0.]}],[{"values":[float("nan")]}]]:
            with patch.object(provider,"send",return_value={"embeddings":broken}):
                with self.assertRaises(provider.Unavailable):
                    provider.vectors(["abc"],provider.VECTOR_MODEL)

    async def test_incomplete_gemini(self):
        self.live_fixture()
        with patch.object(provider,"send",return_value={"candidates":[{"finishReason":"MAX_TOKENS"}]}):
            d=(await self.intent(TEXT)).json()
            self.assertEqual((d["mode"],d["warning"]),("local","INCOMPLETE"))

    async def test_launcher_requires_real_modes(self):
        import run_live
        self.live_fixture()
        with patch.object(provider,"send",side_effect=provider.Unavailable("UPSTREAM_429")):
            with self.assertRaisesRegex(RuntimeError,"UPSTREAM_429"):
                run_live.verify_live()


if __name__ == "__main__":
    unittest.main()
