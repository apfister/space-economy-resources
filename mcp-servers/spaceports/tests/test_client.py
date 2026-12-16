"""Boundary tests catch lost records, incorrect geography, and false source claims."""
import copy
import json
import unittest
from pathlib import Path

import httpx

try:
    from spaceports_mcp.client import SpaceportsClient, SourceError
except ImportError:
    SpaceportsClient = None
    SourceError = RuntimeError

FIXTURES = Path(__file__).parent / "fixtures"
METADATA = json.loads((FIXTURES / "metadata.json").read_text())
FEATURES = json.loads((FIXTURES / "features.json").read_text())


class ClientTests(unittest.TestCase):
    def client(self, handler=None):
        if SpaceportsClient is None:
            self.fail("Spaceport lookup is not implemented yet")
        def standard(request):
            if request.url.path.endswith("/query"):
                return httpx.Response(200, json=FEATURES)
            return httpx.Response(200, json=METADATA)
        http = httpx.Client(transport=httpx.MockTransport(handler or standard))
        self.addCleanup(http.close)
        return SpaceportsClient(http_client=http)

    def test_state_abbreviation_returns_only_texas_facilities(self):
        result = self.client().list_spaceports(state="TX")
        self.assertEqual([x["id"] for x in result["spaceports"]], [15,16,17,18])
        self.assertEqual(result["total_in_source"], 20)
        self.assertEqual(result["count"], 4)

    def test_combined_filters_match_name_launch_and_source_license(self):
        result = self.client().list_spaceports(state="florida", name="space", launch_type="vertical", license_category="federal")
        self.assertEqual([r["id"] for r in result["spaceports"]], [6,7])

    def test_unknown_state_is_rejected_instead_of_silently_ignored(self):
        with self.assertRaises(ValueError):
            self.client().list_spaceports(state="not a state")

    def test_quotes_are_literal_search_not_arcgis_sql(self):
        self.assertEqual(self.client().list_spaceports(name="' OR 1=1 --")["count"], 0)

    def test_site_detail_uses_wgs84_coordinates_and_preserves_source_attributes(self):
        result = self.client().get_spaceport(13)
        self.assertEqual(result["spaceport"]["name"], "Spaceport America")
        self.assertEqual(result["spaceport"]["state"], "New Mexico")
        self.assertAlmostEqual(result["spaceport"]["longitude"], -106.9754347, places=6)
        self.assertIn("raw_attributes", result["spaceport"])

    def test_source_dates_are_distinct_from_fetch_time_and_authorization(self):
        src = self.client().list_spaceports()["source"]
        self.assertEqual(src["compiled_date"], "2023-08-08")
        self.assertEqual(src["layer_last_edited_at"], "2025-05-27T16:16:58.154000+00:00")
        self.assertIn("retrieved_at", src)
        self.assertFalse(src["current_authorization_verified"])

    def test_nearest_lookup_orders_by_distance_and_applies_radius(self):
        result = self.client().nearby_spaceports(34.64820179, -86.77457418, radius_km=1)
        self.assertEqual([r["id"] for r in result["spaceports"]], [1])
        self.assertAlmostEqual(result["spaceports"][0]["distance_km"], 0, places=5)

    def test_nearest_lookup_enforces_limit(self):
        result = self.client().nearby_spaceports(34.64820179, -86.77457418, limit=2)
        self.assertEqual(len(result["spaceports"]), 2)
        self.assertLess(result["spaceports"][0]["distance_km"], result["spaceports"][1]["distance_km"])

    def test_invalid_coordinates_and_radius_do_not_make_requests(self):
        def forbidden(request):
            self.fail("Invalid geography made a network request")
        client = self.client(forbidden)
        for lat,lon,radius,limit in [(91,0,None,10),(0,181,None,10),(float('nan'),0,None,10),(0,0,-1,10),(0,0,None,0)]:
            with self.subTest(lat=lat,lon=lon,radius=radius,limit=limit), self.assertRaises(ValueError):
                client.nearby_spaceports(lat,lon,radius,limit)

    def test_geojson_uses_longitude_latitude_and_filtered_features(self):
        result = self.client().spaceports_geojson(state="AL")
        self.assertEqual(result["type"], "FeatureCollection")
        self.assertEqual(len(result["features"]),1)
        self.assertEqual(result["features"][0]["geometry"]["type"], "Point")
        lon,lat = result["features"][0]["geometry"]["coordinates"]
        self.assertAlmostEqual(lon,-86.77457418)
        self.assertAlmostEqual(lat,34.64820179)
        self.assertIn("source",result)

    def test_missing_site_is_explicit(self):
        with self.assertRaises(LookupError):
            self.client().get_spaceport(999999)

    def test_arcgis_http_200_error_is_not_an_empty_success(self):
        def broken(request):
            return httpx.Response(200,json={"error":{"code":499,"message":"Token Required","details":[]}})
        with self.assertRaisesRegex(SourceError,"499"):
            self.client(broken).list_spaceports()

    def test_upstream_http_failure_is_explicit(self):
        with self.assertRaises(SourceError):
            self.client(lambda r:httpx.Response(503,text="Unavailable")).list_spaceports()

    def test_timeout_is_explicit(self):
        def timeout(request):
            raise httpx.ReadTimeout("Timed out",request=request)
        with self.assertRaises(SourceError):
            self.client(timeout).list_spaceports()

    def test_missing_schema_field_is_not_a_false_empty_result(self):
        metadata=copy.deepcopy(METADATA)
        metadata["fields"]=[f for f in metadata["fields"] if f["name"]!="Launch_Type"]
        with self.assertRaises(SourceError):
            self.client(lambda r:httpx.Response(200,json=metadata)).list_spaceports()

    def test_pagination_does_not_drop_later_records(self):
        def paged(request):
            if not request.url.path.endswith('/query'):
                return httpx.Response(200,json=METADATA)
            offset=int(request.url.params.get('resultOffset',0))
            return httpx.Response(200,json={"features":FEATURES["features"][offset:offset+7],"exceededTransferLimit":offset+7<20})
        self.assertEqual(self.client(paged).list_spaceports()["count"],20)

    def test_stalled_pagination_fails_instead_of_hanging_or_returning_partial_data(self):
        def stalled(request):
            payload=METADATA if not request.url.path.endswith('/query') else {"features":[],"exceededTransferLimit":True}
            return httpx.Response(200,json=payload)
        with self.assertRaises(SourceError):
            self.client(stalled).list_spaceports()

    def test_missing_coordinates_remain_unknown_and_are_excluded_from_nearby(self):
        data=copy.deepcopy(FEATURES)
        data["features"][0].pop("geometry")
        data["features"][0]["attributes"]["X"]=None
        data["features"][0]["attributes"]["Y"]=None
        def partial(request):
            return httpx.Response(200,json=data if request.url.path.endswith('/query') else METADATA)
        client=self.client(partial)
        self.assertIsNone(client.get_spaceport(1)["spaceport"]["latitude"])
        result=client.nearby_spaceports(34.64820179,-86.77457418,radius_km=1)
        self.assertEqual(result["count"],0)
        self.assertEqual(result["excluded_missing_coordinates"],1)

    def test_source_info_reads_schema_and_vintage_without_claiming_current_licenses(self):
        result=self.client().source_info()
        self.assertIn('Launch_Type',result['fields'])
        self.assertFalse(result['current_authorization_verified'])


if __name__=='__main__':
    unittest.main()
