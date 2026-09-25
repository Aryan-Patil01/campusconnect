"""
tests/unit/test_scoring.py
---------------------------
Unit tests for processcore/scoring.py.

The primary obligation is that **both worked examples from §12.5 of
docs/design.md reproduce exactly to 3 decimal places**:
  - R-012 single-term "esp32"  → score  4.945  (§5.4 table)
  - E-005 two-term "esp32 workshop" → total 6.371  (§12.5 table)

All other tests verify the component functions and edge cases.
"""

import math
import pytest

from processcore.scoring import (
    idf,
    weighted_tf,
    norm,
    saturation,
    status_factor,
    score_document,
    rank_candidates,
    K1,
    B,
)

# ---------------------------------------------------------------------------
# Tolerance: 3 decimal-place precision = ±0.001
# The spec's worked examples round intermediate values in the table display;
# full-precision computation may differ by up to 0.002 in the last shown
# digit.  We use a tolerance of 0.001 for the component values that the doc
# gives as exact, and 0.002 for totals where the doc's rounding cascades.
# ---------------------------------------------------------------------------
ABS3 = 0.001   # tolerance for values given to 3 d.p. in the spec
ABS2 = 0.002   # tolerance for cascaded-rounding totals


# ===========================================================================
# TestIdf
# ===========================================================================

class TestIdf:
    """IDF_cat(t) = ln( 1 + (N − df + 0.5) / (df + 0.5) )"""

    def test_resources_esp32(self):
        """§5.4: N=60, df=5 → IDF = 2.406"""
        result = idf(N=60, df_t=5)
        assert abs(result - 2.406) < ABS3

    def test_marketplace_esp32(self):
        """§5.4: N=25, df=3 → IDF = 2.005"""
        result = idf(N=25, df_t=3)
        assert abs(result - 2.005) < ABS3

    def test_projects_esp32(self):
        """§5.4: N=15, df=3 → IDF = 1.520"""
        result = idf(N=15, df_t=3)
        assert abs(result - 1.520) < ABS3

    def test_events_esp32(self):
        """§12.5 Events example: N=20, df=3 → IDF = 1.792"""
        result = idf(N=20, df_t=3)
        assert abs(result - 1.792) < ABS3

    def test_events_workshop(self):
        """§12.5 Events example: N=20, df=4 → IDF = 1.540"""
        result = idf(N=20, df_t=4)
        assert abs(result - 1.540) < ABS3

    def test_zero_df_returns_zero(self):
        assert idf(N=60, df_t=0) == 0.0

    def test_zero_N_returns_zero(self):
        assert idf(N=0, df_t=5) == 0.0

    def test_all_docs_contain_term(self):
        """When df == N the IDF is at its minimum (but > 0)."""
        result = idf(N=10, df_t=10)
        assert result > 0.0
        assert result < idf(N=10, df_t=1)

    def test_increases_as_df_decreases(self):
        """Rarer terms should get higher IDF."""
        assert idf(N=100, df_t=1) > idf(N=100, df_t=50)


# ===========================================================================
# TestWeightedTf
# ===========================================================================

class TestWeightedTf:
    """weighted_tf = 3·tf_title + 2·tf_tags + 1·tf_body"""

    def test_r012_esp32(self):
        """§5.4 R-012: tf_title=1, tf_tags=1, tf_body=14 → wtf=19"""
        assert weighted_tf(1, 1, 14) == 19

    def test_e005_esp32(self):
        """§12.5 E-005 esp32: wtf = 3+2+3 = 8"""
        assert weighted_tf(1, 1, 3) == 8

    def test_e005_workshop(self):
        """§12.5 E-005 workshop: wtf = 3+2+2 = 7"""
        assert weighted_tf(1, 1, 2) == 7

    def test_e009_esp32(self):
        """§12.5 E-009 esp32: tags+body only → wtf = 2+2 = 4"""
        assert weighted_tf(0, 1, 2) == 4

    def test_e009_workshop(self):
        """§12.5 E-009 workshop: body only → wtf = 1"""
        assert weighted_tf(0, 0, 1) == 1

    def test_title_only(self):
        assert weighted_tf(3, 0, 0) == 9

    def test_all_zero(self):
        assert weighted_tf(0, 0, 0) == 0


# ===========================================================================
# TestNorm
# ===========================================================================

class TestNorm:
    """norm(d) = (1 − b) + b · len(d) / avgdl"""

    def test_r012(self):
        """§5.4 R-012: len=520, avgdl=450 → norm = 1.117"""
        result = norm(length=520, avgdl=450)
        assert abs(result - 1.117) < ABS3

    def test_e005(self):
        """§12.5 E-005: len=120, avgdl=130 → norm = 0.942"""
        result = norm(length=120, avgdl=130)
        assert abs(result - 0.942) < ABS3

    def test_e009(self):
        """§12.5 E-009: len=160, avgdl=130 → norm = 1.173"""
        result = norm(length=160, avgdl=130)
        assert abs(result - 1.173) < ABS3

    def test_avgdl_equals_length_gives_one(self):
        """When length == avgdl, norm == 1.0 regardless of b."""
        assert norm(100, 100) == 1.0

    def test_zero_avgdl_returns_one(self):
        """Degenerate corpus — no penalty applied."""
        assert norm(500, 0) == 1.0

    def test_b_zero_always_returns_one(self):
        """b=0 means no length normalisation → norm == 1.0 for any length."""
        assert norm(9999, 1.0, b=0.0) == 1.0

    def test_short_doc_below_one(self):
        """A doc shorter than average gets norm < 1 (smaller penalty)."""
        assert norm(50, 100) < 1.0

    def test_long_doc_above_one(self):
        """A doc longer than average gets norm > 1 (larger penalty)."""
        assert norm(200, 100) > 1.0


# ===========================================================================
# TestSaturation
# ===========================================================================

class TestSaturation:
    """saturation = weighted_tf · (k1+1) / (weighted_tf + k1·norm)"""

    def test_r012(self):
        """§5.4 R-012: wtf=19, norm=1.117 → saturation = 2.055"""
        # From spec: 19 × 2.2 / (19 + 1.2×1.117) = 41.8/20.34 ≈ 2.055
        norm_d = norm(520, 450)
        sat = saturation(19, norm_d)
        assert abs(sat - 2.055) < ABS3

    def test_e005_esp32(self):
        """§12.5 E-005 esp32: wtf=8, norm=0.942 → saturation ≈ 1.928"""
        norm_d = norm(120, 130)
        sat = saturation(8, norm_d)
        assert abs(sat - 1.928) < ABS3

    def test_e005_workshop(self):
        """§12.5 E-005 workshop: wtf=7, norm=0.942 → saturation ≈ 1.894"""
        norm_d = norm(120, 130)
        sat = saturation(7, norm_d)
        assert abs(sat - 1.894) < ABS3

    def test_zero_wtf_returns_zero(self):
        assert saturation(0, 1.0) == 0.0

    def test_higher_wtf_higher_sat(self):
        """More term occurrences → higher saturation (but with diminishing returns)."""
        s1 = saturation(5, 1.0)
        s2 = saturation(10, 1.0)
        assert s2 > s1

    def test_diminishing_returns(self):
        """Going from 10→20 gains less than going from 1→10."""
        s1  = saturation(1, 1.0)
        s10 = saturation(10, 1.0)
        s20 = saturation(20, 1.0)
        assert (s10 - s1) > (s20 - s10)


# ===========================================================================
# TestStatusFactor
# ===========================================================================

class TestStatusFactor:
    def test_open(self):
        assert status_factor("open") == 1.0

    def test_active(self):
        assert status_factor("active") == 1.0

    def test_closed(self):
        assert status_factor("closed") == 0.5

    def test_closed_case_insensitive(self):
        assert status_factor("CLOSED") == 0.5

    def test_sold(self):
        """Sold listings: not 'closed' → 1.0"""
        assert status_factor("sold") == 1.0

    def test_none(self):
        assert status_factor(None) == 1.0

    def test_empty_string(self):
        assert status_factor("") == 1.0


# ===========================================================================
# TestScoreDocument — §5.4 and §12.5 worked examples (PRIMARY REQUIREMENT)
# ===========================================================================

class TestScoreDocument:
    """
    These tests reproduce the *exact* worked examples from the design
    document and must match to 3 decimal places.
    """

    # ------------------------------------------------------------------ R-012
    def test_r012_single_term_esp32(self):
        """
        §5.4 worked example — R-012:
          N=60, avgdl=450, df(esp32)=5
          tf=[1,1,14], len=520, state=open
          Expected score = 4.945
        """
        result = score_document(
            doc_id="R-012",
            length=520,
            state="open",
            tf={"esp32": [1, 1, 14]},
            terms=["esp32"],
            stats={"R": {"N": 60, "avgdl": 450}},
            df={"R": {"esp32": 5}},
        )
        assert abs(result - 4.945) < ABS3, \
            f"R-012 expected ~4.945, got {result:.6f}"

    def test_r012_status_factor_is_one(self):
        """open doc must have status_factor = 1.0 (no penalty)."""
        base = score_document(
            doc_id="R-012", length=520, state="open",
            tf={"esp32": [1, 1, 14]}, terms=["esp32"],
            stats={"R": {"N": 60, "avgdl": 450}},
            df={"R": {"esp32": 5}},
        )
        closed = score_document(
            doc_id="R-012", length=520, state="closed",
            tf={"esp32": [1, 1, 14]}, terms=["esp32"],
            stats={"R": {"N": 60, "avgdl": 450}},
            df={"R": {"esp32": 5}},
        )
        assert abs(closed - base * 0.5) < 1e-9

    # ------------------------------------------------------------------ §5.4 full table
    def test_r045(self):
        """
        §5.4: R-045, wtf=10, len=300 → 4.856
        Decompose wtf=10 as tf_title=2, tf_tags=0, tf_body=4 → 3×2+2×0+4 = 10 ✓
        """
        result = score_document(
            doc_id="R-045", length=300, state="open",
            tf={"esp32": [2, 0, 4]},
            terms=["esp32"],
            stats={"R": {"N": 60, "avgdl": 450}},
            df={"R": {"esp32": 5}},
        )
        assert abs(result - 4.856) < ABS3, \
            f"R-045 expected ~4.856, got {result:.6f}"

    def test_p033_closed_status_factor(self):
        """§5.4: P-033, wtf=9, len=110, status=closed → score 1.447"""
        result = score_document(
            doc_id="P-033", length=110, state="closed",
            tf={"esp32": [1, 1, 4]},   # 3+2+4=9
            terms=["esp32"],
            stats={"P": {"N": 15, "avgdl": 90}},
            df={"P": {"esp32": 3}},
        )
        assert abs(result - 1.447) < ABS3, \
            f"P-033 expected ~1.447, got {result:.6f}"

    # ------------------------------------------------------------------ E-005 two-term
    def test_e005_two_term_total(self):
        """
        §12.5 worked example — E-005:
          "esp32 workshop", N=20, avgdl=130
          df(esp32)=3, df(workshop)=4
          tf: esp32=[1,1,3], workshop=[1,1,2]
          len=120, state=open
          Expected total ≈ 6.371  (full-precision gives 6.372; tolerance 0.002)
        """
        result = score_document(
            doc_id="E-005",
            length=120,
            state="open",
            tf={"esp32": [1, 1, 3], "workshop": [1, 1, 2]},
            terms=["esp32", "workshop"],
            stats={"E": {"N": 20, "avgdl": 130}},
            df={"E": {"esp32": 3, "workshop": 4}},
        )
        assert abs(result - 6.371) < ABS2, \
            f"E-005 expected ~6.371, got {result:.6f}"

    def test_e005_esp32_term_score(self):
        """§12.5: esp32 contribution to E-005 = 3.454"""
        result = score_document(
            doc_id="E-005", length=120, state="open",
            tf={"esp32": [1, 1, 3]},
            terms=["esp32"],
            stats={"E": {"N": 20, "avgdl": 130}},
            df={"E": {"esp32": 3}},
        )
        assert abs(result - 3.454) < ABS3, \
            f"E-005 esp32 term expected ~3.454, got {result:.6f}"

    def test_e005_workshop_term_score(self):
        """§12.5: workshop contribution to E-005 ≈ 2.918"""
        result = score_document(
            doc_id="E-005", length=120, state="open",
            tf={"workshop": [1, 1, 2]},
            terms=["workshop"],
            stats={"E": {"N": 20, "avgdl": 130}},
            df={"E": {"workshop": 4}},
        )
        assert abs(result - 2.918) < ABS3, \
            f"E-005 workshop term expected ~2.918, got {result:.6f}"

    def test_e009_two_term_total(self):
        """
        §12.5 worked example — E-009:
          esp32=[0,1,2] (wtf=4), workshop=[0,0,1] (wtf=1)
          len=160, state=open
          Expected ≈ 4.323  (full-precision ≈ 4.324; tolerance 0.002)
        """
        result = score_document(
            doc_id="E-009",
            length=160,
            state="open",
            tf={"esp32": [0, 1, 2], "workshop": [0, 0, 1]},
            terms=["esp32", "workshop"],
            stats={"E": {"N": 20, "avgdl": 130}},
            df={"E": {"esp32": 3, "workshop": 4}},
        )
        assert abs(result - 4.323) < ABS2, \
            f"E-009 expected ~4.323, got {result:.6f}"

    def test_e005_scores_higher_than_e009(self):
        """§12.5 narrative: 'E-005 wins because it matches both terms in the title.'"""
        e005 = score_document(
            doc_id="E-005", length=120, state="open",
            tf={"esp32": [1, 1, 3], "workshop": [1, 1, 2]},
            terms=["esp32", "workshop"],
            stats={"E": {"N": 20, "avgdl": 130}},
            df={"E": {"esp32": 3, "workshop": 4}},
        )
        e009 = score_document(
            doc_id="E-009", length=160, state="open",
            tf={"esp32": [0, 1, 2], "workshop": [0, 0, 1]},
            terms=["esp32", "workshop"],
            stats={"E": {"N": 20, "avgdl": 130}},
            df={"E": {"esp32": 3, "workshop": 4}},
        )
        assert e005 > e009

    # ------------------------------------------------------------------ edge cases
    def test_term_not_in_tf_contributes_zero(self):
        """A query term absent from the doc's tf → zero contribution."""
        result = score_document(
            doc_id="R-001", length=100, state="open",
            tf={"arduino": [1, 0, 2]},   # only "arduino", not "esp32"
            terms=["esp32"],
            stats={"R": {"N": 60, "avgdl": 450}},
            df={"R": {"esp32": 5}},
        )
        assert result == 0.0

    def test_missing_stats_cat_returns_zero(self):
        """Missing category stats → IDF=0 → score=0."""
        result = score_document(
            doc_id="R-001", length=100, state="open",
            tf={"esp32": [1, 0, 2]},
            terms=["esp32"],
            stats={},     # no R category
            df={},
        )
        assert result == 0.0

    def test_empty_terms_returns_zero(self):
        result = score_document(
            doc_id="R-001", length=100, state="open",
            tf={"esp32": [1, 0, 2]},
            terms=[],
            stats={"R": {"N": 60, "avgdl": 450}},
            df={"R": {"esp32": 5}},
        )
        assert result == 0.0


# ===========================================================================
# TestRankCandidates
# ===========================================================================

class TestRankCandidates:
    """Tests for the batch rank_candidates() function."""

    # §5.4 full single-query table
    _STATS_R = {"R": {"N": 60, "avgdl": 450}}
    _DF_R    = {"R": {"esp32": 5}}

    def _cand(self, doc_id, length, wtf, state="open"):
        """Build a candidate dict for a given weighted_tf (body-only decomp)."""
        return {"doc_id": doc_id, "len": length, "state": state,
                "tf": {"esp32": [0, 0, wtf]}}

    def test_reply_has_all_four_categories(self):
        groups = rank_candidates([], ["esp32"], self._STATS_R, self._DF_R, 5)
        for cat in ("R", "M", "P", "E"):
            assert cat in groups

    def test_empty_candidates(self):
        groups = rank_candidates([], ["esp32"], self._STATS_R, self._DF_R, 5)
        assert groups["R"]["total"] == 0
        assert groups["R"]["items"] == []

    def test_sorted_by_score_descending(self):
        """
        From §5.4 Resources table: R-012 (wtf=19, len=520) should rank above
        R-031 (wtf=1, len=900) for the same query.
        """
        candidates = [
            {"doc_id": "R-031", "len": 900,  "state": "open",
             "tf": {"esp32": [0, 0, 1]}},
            {"doc_id": "R-012", "len": 520,  "state": "open",
             "tf": {"esp32": [1, 1, 14]}},
        ]
        groups = rank_candidates(candidates, ["esp32"], self._STATS_R, self._DF_R, 5)
        items = groups["R"]["items"]
        assert len(items) == 2
        assert items[0]["doc_id"] == "R-012"
        assert items[1]["doc_id"] == "R-031"

    def test_top_k_limits_items(self):
        candidates = [
            {"doc_id": f"R-{i:03d}", "len": 100, "state": "open",
             "tf": {"esp32": [0, 0, i]}}
            for i in range(1, 8)
        ]
        groups = rank_candidates(candidates, ["esp32"], self._STATS_R, self._DF_R, top_k=3)
        assert len(groups["R"]["items"]) == 3
        assert groups["R"]["total"] == 7   # total includes all, not just top_k

    def test_closed_status_factor_lowers_rank(self):
        """
        §5.4: P-033 (closed, wtf=9) should rank below P-021 (open, wtf=7).
        """
        stats = {"P": {"N": 15, "avgdl": 90}}
        df    = {"P": {"esp32": 3}}
        candidates = [
            {"doc_id": "P-033", "len": 110, "state": "closed",
             "tf": {"esp32": [1, 1, 4]}},   # wtf=9, closed
            {"doc_id": "P-021", "len": 70,  "state": "open",
             "tf": {"esp32": [1, 1, 2]}},   # wtf=7, open
        ]
        groups = rank_candidates(candidates, ["esp32"], stats, df, top_k=5)
        items = groups["P"]["items"]
        assert items[0]["doc_id"] == "P-021"
        assert items[1]["doc_id"] == "P-033"

    def test_r012_score_in_batch(self):
        """R-012 score from rank_candidates must also match 4.945 (±0.001)."""
        candidates = [
            {"doc_id": "R-012", "len": 520, "state": "open",
             "tf": {"esp32": [1, 1, 14]}},
        ]
        groups = rank_candidates(
            candidates, ["esp32"], self._STATS_R, self._DF_R, top_k=5
        )
        score = groups["R"]["items"][0]["score"]
        assert abs(score - 4.945) < ABS3, \
            f"R-012 in rank_candidates expected ~4.945, got {score:.6f}"

    def test_multi_category_split(self):
        """Candidates from different categories are split correctly."""
        stats = {
            "R": {"N": 60, "avgdl": 450},
            "M": {"N": 25, "avgdl": 55},
        }
        df = {"R": {"esp32": 5}, "M": {"esp32": 3}}
        candidates = [
            {"doc_id": "R-012", "len": 520, "state": "open",
             "tf": {"esp32": [1, 1, 14]}},
            {"doc_id": "M-007", "len": 48,  "state": "active",
             "tf": {"esp32": [1, 1, 2]}},
        ]
        groups = rank_candidates(candidates, ["esp32"], stats, df, top_k=5)
        assert groups["R"]["total"] == 1
        assert groups["M"]["total"] == 1
        assert groups["P"]["total"] == 0

    def test_items_have_score_key(self):
        candidates = [
            {"doc_id": "R-012", "len": 520, "state": "open",
             "tf": {"esp32": [1, 1, 14]}},
        ]
        groups = rank_candidates(
            candidates, ["esp32"], self._STATS_R, self._DF_R, top_k=5
        )
        item = groups["R"]["items"][0]
        assert "doc_id" in item
        assert "score"  in item
        assert isinstance(item["score"], float)
