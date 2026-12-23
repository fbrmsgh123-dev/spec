"""
SpecMatcher: 노트북 load_and_process_data() 의 로드/매칭 로직을 한 건 단위로 호출 가능하게 만든 클래스.
점수 계산은 노트북과 동일하며, 추가로 상위 N개 후보 목록을 함께 반환합니다.
"""
import os
from functools import lru_cache

import pandas as pd

from matcher_core import (
    RE_NON_ALNUM_UPPER,
    RE_ALNUM_TOKENS,
    extract_norm_numbers,
    evaluate_text_match,
    build_candidates,
)


def _read_csv(folder, name, **kw):
    """파일명 대소문자 차이를 허용하고 cp949 → utf-8 순으로 읽기."""
    path = os.path.join(folder, name)
    if not os.path.exists(path):
        for f in os.listdir(folder):
            if f.lower() == name.lower():
                path = os.path.join(folder, f)
                break
    try:
        return pd.read_csv(path, encoding="cp949", **kw)
    except UnicodeDecodeError:
        return pd.read_csv(path, encoding="utf-8-sig", **kw)


class SpecMatcher:
    def __init__(self, data_dir):
        self.data_dir = data_dir
        self._load()
        self._dem_cache = {}

    # ------------------------------------------------------------------
    # 데이터 로드 (노트북 1~3단계와 동일)
    # ------------------------------------------------------------------
    def _load(self):
        # 1. PRKD (ITEM → HITEM 점수)
        df_prkd = _read_csv(self.data_dir, "PRKD.csv", usecols=[0, 1, 2], header=None)
        self.item_hitem_map = {}
        for row in df_prkd.itertuples(index=False):
            item = str(row[0]).strip()
            hitem = str(row[1]).strip()
            try:
                score_val = float(row[2]) if pd.notna(row[2]) else 0.0
            except ValueError:
                score_val = 0.0
            self.item_hitem_map.setdefault(item, {})[hitem] = score_val
        self.prkd_best_hitem_map = {
            item: max(hmap, key=hmap.get) if hmap else ""
            for item, hmap in self.item_hitem_map.items()
        }
        self.items = sorted(k for k in self.item_hitem_map if k.upper() != "ITEM")

        # 2. DEMANDER (고객사 → SPECBODY 점수)
        df_dem = _read_csv(self.data_dir, "DEMANDER.csv", usecols=[0, 1, 2], header=None)
        self.demander_point_list = []
        names = set()
        for row in df_dem.itertuples(index=False):
            d_name = str(row[0]).strip().upper()
            s_body = str(row[1]).strip().upper()
            try:
                d_point = float(row[2]) if pd.notna(row[2]) else 0.0
            except ValueError:
                d_point = 0.0
            self.demander_point_list.append({
                "name_clean": RE_NON_ALNUM_UPPER.sub("", d_name),
                "tokens": frozenset(RE_ALNUM_TOKENS.findall(d_name)),
                "body_clean": RE_NON_ALNUM_UPPER.sub("", s_body),
                "point": d_point,
            })
            if d_name != "DEMANDER":
                names.add(str(row[0]).strip())
        self.demanders = sorted(names)

        # 3. SPEC1 (사내 규격)
        df_spec = _read_csv(self.data_dir, "SPEC1.csv", usecols=[0, 1, 2])
        self.spec_data_list = []
        for row in df_spec.itertuples(index=False):
            hitem_str = str(row[0]).strip() if pd.notna(row[0]) else ""
            spec_body = str(row[1]).strip() if pd.notna(row[1]) else ""
            spec_name = str(row[2]).strip() if pd.notna(row[2]) else ""
            if not spec_name:
                continue
            has_alpha = any(c.isalpha() for c in spec_name)
            s_len = len(spec_name)
            self.spec_data_list.append({
                "spec": spec_name,
                "spec_body": spec_body,
                "spec_body_clean": RE_NON_ALNUM_UPPER.sub("", spec_body.upper()),
                "hitems": [hitem_str] if hitem_str else [],
                "len": s_len,
                "min_target_len": s_len * 0.6,
                "threshold": 0.9 if s_len <= 3 else 0.6,
                "filter_set": frozenset(c for c in spec_name if c.isalpha()) if has_alpha else frozenset(spec_name),
                "nums": extract_norm_numbers(spec_name),
                "real_len": s_len - spec_name.count("-"),
                "has_alpha": has_alpha,
            })

    @property
    def stats(self):
        return {
            "SPEC": len(self.spec_data_list),
            "PRKD ITEM": len(self.items),
            "DEMANDER": len(self.demanders),
        }

    # ------------------------------------------------------------------
    # 고객사 가산점 (노트북 get_demander_bonuses 와 동일)
    # ------------------------------------------------------------------
    def get_demander_bonuses(self, raw_dem_upper):
        if raw_dem_upper in self._dem_cache:
            return self._dem_cache[raw_dem_upper]
        bonuses = {}
        if raw_dem_upper:
            raw_dem_clean = RE_NON_ALNUM_UPPER.sub("", raw_dem_upper)
            raw_tokens = frozenset(RE_ALNUM_TOKENS.findall(raw_dem_upper))
            for d in self.demander_point_list:
                is_match = False
                if raw_tokens and d["tokens"] and not raw_tokens.isdisjoint(d["tokens"]):
                    is_match = True
                elif len(raw_dem_clean) >= 4 and len(d["name_clean"]) >= 4:
                    if d["name_clean"] in raw_dem_clean or raw_dem_clean in d["name_clean"]:
                        is_match = True
                if is_match and (d["body_clean"] not in bonuses or d["point"] > bonuses[d["body_clean"]]):
                    bonuses[d["body_clean"]] = d["point"]
        self._dem_cache[raw_dem_upper] = bonuses
        return bonuses

    # ------------------------------------------------------------------
    # 단건 매칭 (노트북 match_single_row 와 동일한 선택 규칙 + 상위 후보 수집)
    # ------------------------------------------------------------------
    def match(self, demander, item, grade, top_n=10):
        raw_dem_upper = str(demander or "").strip().upper()
        raw_item = str(item or "").strip()
        str_rawg = str(grade or "").strip()
        return self._match_cached(raw_dem_upper, raw_item, str_rawg, top_n)

    @lru_cache(maxsize=20000)
    def _match_cached(self, raw_dem_upper, raw_item, str_rawg, top_n):
        dem_bonuses = self.get_demander_bonuses(raw_dem_upper)
        target_hitems_map = self.item_hitem_map.get(raw_item, {})
        candidates = build_candidates(str_rawg)

        final = {
            "score": -1.0, "spec": None, "spec_body": "", "hitems": [], "used_text": "",
            "tie": 0, "source": "", "ratio": 0.0, "info": "", "dem_bonus": 0.0, "hitem_bonus": 0.0,
        }
        ranking = {}  # spec index -> 해당 규격이 얻은 최고 점수 정보

        for cand in candidates:
            target_text = cand["text"]
            c_best = {"score": -1.0, "spec": None, "spec_body": "", "hitems": [], "tie": 0,
                      "ratio": 0.0, "info": "", "dem_bonus": 0.0, "hitem_bonus": 0.0}

            for idx, s in enumerate(self.spec_data_list):
                if cand["len"] < s["min_target_len"]:
                    continue
                if s["nums"] and not s["nums"].issubset(cand["nums"]):
                    continue
                if cand["set"].isdisjoint(s["filter_set"]):
                    continue
                res = evaluate_text_match(s["spec"], s["real_len"], s["has_alpha"], s["threshold"], target_text)
                if res is None:
                    continue
                base_score, ratio, _ = res

                hitem_bonus, is_hitem = 0.0, False
                if target_hitems_map and s["hitems"]:
                    for h in s["hitems"]:
                        if h in target_hitems_map:
                            is_hitem, hitem_bonus = True, target_hitems_map[h]
                            break
                dem_bonus, is_dem = 0.0, False
                if dem_bonuses and s["spec_body_clean"] in dem_bonuses:
                    dem_bonus, is_dem = dem_bonuses[s["spec_body_clean"]], True

                score = base_score + hitem_bonus + dem_bonus

                # 상위 후보 목록용 (규격별 최고점 유지)
                prev = ranking.get(idx)
                if prev is None or score > prev["점수"]:
                    ranking[idx] = {
                        "사내 규격(SPEC)": s["spec"],
                        "HITEM": ",".join(s["hitems"]),
                        "SPECBODY": s["spec_body"],
                        "점수": score,
                        "텍스트점수": base_score,
                        "HITEM 가산": hitem_bonus,
                        "고객사 가산": dem_bonus,
                        "일치율": ratio,
                        "비교 텍스트": target_text + cand["note"],
                    }

                if score > c_best["score"]:
                    parts = []
                    if is_hitem:
                        parts.append(f"HITEM+{hitem_bonus}")
                    if is_dem:
                        parts.append(f"DEMANDER+{dem_bonus}")
                    c_best.update(score=score, spec=s["spec"], spec_body=s["spec_body"], hitems=s["hitems"],
                                  tie=1, ratio=ratio, dem_bonus=dem_bonus, hitem_bonus=hitem_bonus,
                                  info=f" ({', '.join(parts)})" if parts else "")
                elif score == c_best["score"] and score > 0:
                    c_best["tie"] += 1

            if c_best["score"] > final["score"] or (c_best["score"] == final["score"] == -1.0):
                final.update(c_best)
                final["used_text"] = target_text
                final["source"] = cand["source"] + cand["note"]

        top = sorted(ranking.values(), key=lambda r: -r["점수"])[:top_n]
        return {
            "DEMANDER": raw_dem_upper,
            "RAW_ITEM": raw_item,
            "Original_RAWG": str_rawg,
            "Used_Target_Text": final["used_text"],
            "Source_Type": final["source"] + final["info"],
            "PRKD_Best_HITEM": self.prkd_best_hitem_map.get(raw_item, ""),
            "Demander_Bonus": final["dem_bonus"],
            "HITEM_Bonus": final["hitem_bonus"],
            "Match_Ratio": final["ratio"],
            "Score": final["score"],
            "Tie_Count": final["tie"],
            "Matched_SPEC_HITEM": ",".join(final["hitems"]) if final["hitems"] else "",
            "Matched_SPECBODY": final["spec_body"],
            "Best_Match_SPEC": final["spec"],
            "candidates": build_candidates(str_rawg),
            "top": top,
        }
