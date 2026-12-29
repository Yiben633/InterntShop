"""Offline tests. All provider calls are blocked or replaced by fixtures."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import httpx

import provider
from app import app, local_parse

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
