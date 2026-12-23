"""
고객사 규격약호 → 사내 규격약호 매칭 화면
실행:  streamlit run app.py
"""
import io
import os

import pandas as pd
import streamlit as st

from matcher import SpecMatcher

DEFAULT_DATA_DIR = os.path.abspath(
    os.path.join(os.path.dirname(__file__), "..", "글로벌 수주 검토(신규)")
)

st.set_page_config(page_title="규격약호 매칭", page_icon="🔎", layout="wide")


@st.cache_resource(show_spinner="기준 데이터(SPEC1 / PRKD / DEMANDER) 로딩 중...")
def load_matcher(data_dir, mtimes):
    # mtimes 는 CSV 수정 시 캐시를 갱신하기 위한 키
    return SpecMatcher(data_dir)


def file_mtimes(data_dir):
    try:
        return tuple(sorted((f, os.path.getmtime(os.path.join(data_dir, f)))
                            for f in os.listdir(data_dir) if f.lower().endswith(".csv")))
    except OSError:
        return ()


def run_match(m, demander, item, grade, ignore_case, top_n=10):
    """원본 입력으로 매칭하고, 옵션이 켜져 있으면 대문자 변환 입력도 매칭해 점수가 높은 쪽을 채택."""
    res = m.match(demander, item, grade, top_n)
    if ignore_case and grade and grade != grade.upper():
        res_up = m.match(demander, item, grade.upper(), top_n)
        if res_up["Score"] > res["Score"]:
            res_up = dict(res_up)
            res_up["Original_RAWG"] = grade
            res_up["Source_Type"] = "대문자변환 " + res_up["Source_Type"]
            return res_up
    return res


# ----------------------------------------------------------------------
# 사이드바: 설정
# ----------------------------------------------------------------------
with st.sidebar:
    st.header("⚙️ 설정")
    data_dir = st.text_input("기준 데이터 폴더", value=DEFAULT_DATA_DIR,
                             help="SPEC1.csv, PRKD.csv, DEMANDER.csv 가 있는 폴더 (읽기 전용으로 사용)")
    ignore_case = st.checkbox("대소문자 무시", value=True,
                              help="소문자로 입력해도 대문자 변환본과 비교해 더 높은 점수를 채택합니다.")
    top_n = st.slider("후보 표시 개수", 3, 30, 10)

if not os.path.isdir(data_dir):
    st.error(f"폴더를 찾을 수 없습니다: {data_dir}")
    st.stop()

try:
    matcher = load_matcher(data_dir, file_mtimes(data_dir))
except Exception as e:
    st.error(f"기준 데이터 로드 실패: {e}")
    st.stop()

with st.sidebar:
    st.divider()
    st.caption("로드된 기준 데이터")
    for k, v in matcher.stats.items():
        st.write(f"- {k}: **{v:,}**건")
    if st.button("🔄 데이터 다시 읽기"):
        load_matcher.clear()
        st.rerun()

st.title("🔎 고객사 규격약호 → 사내 규격약호 매칭")
st.caption("고객사가 보낸 규격약호(도금량·치수가 섞여 있어도 됨)를 입력하면 사내 규격(SPEC1) 중 가장 적합한 규격을 찾아줍니다.")

tab_single, tab_batch, tab_help = st.tabs(["단건 조회", "일괄 변환 (엑셀/CSV)", "매칭 방식 설명"])

# ----------------------------------------------------------------------
# 단건 조회
# ----------------------------------------------------------------------
with tab_single:
    with st.form("single"):
        grade = st.text_input("고객사 규격약호 *", placeholder="예) CR780T/440Y-DP,  HR660Y760T-CP + EG47/47,  DX51D+Z 1.2x1250")
        c1, c2 = st.columns(2)
        with c1:
            dem_opt = ["(선택 안 함)"] + matcher.demanders + ["직접 입력"]
            dem_sel = st.selectbox("고객사 (선택, 가산점용)", dem_opt)
            dem_free = st.text_input("고객사 직접 입력", disabled=False,
                                     help="'직접 입력'을 선택한 경우에만 사용됩니다.")
        with c2:
            item_opt = ["(선택 안 함)"] + matcher.items + ["직접 입력"]
            item_sel = st.selectbox("고객사 품목 ITEM (선택, 가산점용)", item_opt,
                                    help="예) CR, PO, GI, EG ... → PRKD 기준 사내 품종(HITEM) 가산점")
            item_free = st.text_input("품목 직접 입력", help="'직접 입력'을 선택한 경우에만 사용됩니다.")
        submitted = st.form_submit_button("매칭하기", type="primary", width="stretch")

    if submitted:
        if not grade.strip():
            st.warning("고객사 규격약호를 입력해 주세요.")
        else:
            demander = dem_free if dem_sel == "직접 입력" else ("" if dem_sel == "(선택 안 함)" else dem_sel)
            item = item_free if item_sel == "직접 입력" else ("" if item_sel == "(선택 안 함)" else item_sel)
            r = run_match(matcher, demander, item, grade, ignore_case, top_n)

            if r["Best_Match_SPEC"]:
                st.success("매칭 결과")
                k1, k2, k3, k4 = st.columns(4)
                k1.metric("사내 규격약호", r["Best_Match_SPEC"])
                k2.metric("사내 품종(HITEM)", r["Matched_SPEC_HITEM"] or "-")
                k3.metric("규격 체계(SPECBODY)", r["Matched_SPECBODY"] or "-")
                k4.metric("일치율", f"{r['Match_Ratio']:.1%}")
                if r["Tie_Count"] > 1:
                    st.info(f"동점 후보가 {r['Tie_Count']}개 있습니다. 아래 후보 목록을 함께 확인하세요.")
                st.caption(
                    f"점수 {r['Score']:,.1f}  (HITEM 가산 {r['HITEM_Bonus']:,.0f} · 고객사 가산 {r['Demander_Bonus']:,.1f})"
                    f"  ·  비교에 사용된 텍스트: `{r['Used_Target_Text']}`  ·  {r['Source_Type']}"
                )
            else:
                st.error("매칭되는 사내 규격을 찾지 못했습니다. 규격 표기를 확인하거나 SPEC1.csv 에 규격 추가가 필요할 수 있습니다.")

            if r["top"]:
                st.subheader("후보 규격 목록")
                df_top = pd.DataFrame(r["top"])
                df_top["일치율"] = df_top["일치율"].map(lambda x: f"{x:.1%}")
                st.dataframe(df_top, width="stretch", hide_index=True)

            with st.expander("전처리 과정 보기 (도금량·치수 제거 후 생성된 비교 텍스트)"):
                if r["candidates"]:
                    st.table(pd.DataFrame([{"비교 텍스트": c["text"], "변환": c["note"].strip() or "원본(정제)"}
                                           for c in r["candidates"]]))
                else:
                    st.write("정제 후 남은 텍스트가 없습니다.")

# ----------------------------------------------------------------------
# 일괄 변환
# ----------------------------------------------------------------------
with tab_batch:
    st.write("고객사 규격 목록 파일(엑셀/CSV)을 올리면 전체를 한 번에 변환합니다. (예: RAW1.csv 형식)")
    up = st.file_uploader("파일 업로드", type=["xlsx", "xls", "csv"])
    if up is not None:
        try:
            if up.name.lower().endswith(".csv"):
                raw = up.getvalue()
                try:
                    df_in = pd.read_csv(io.BytesIO(raw), encoding="cp949")
                except UnicodeDecodeError:
                    df_in = pd.read_csv(io.BytesIO(raw), encoding="utf-8-sig")
            else:
                df_in = pd.read_excel(up)
        except Exception as e:
            st.error(f"파일을 읽을 수 없습니다: {e}")
            st.stop()

        df_in.columns = [str(c).replace("\n", " ").strip() for c in df_in.columns]
        st.dataframe(df_in.head(10), width="stretch")
        cols = list(df_in.columns)

        def guess(keys, default):
            for i, c in enumerate(cols):
                if any(k in c.upper().replace(" ", "") for k in keys):
                    return i + 1
            return default

        none = "(없음)"
        c1, c2, c3 = st.columns(3)
        g_col = c1.selectbox("고객사 규격약호 열 *", cols, index=guess(["GRADE", "규격", "SPEC"], len(cols)) - 1)
        d_col = c2.selectbox("고객사 열", [none] + cols, index=guess(["DEMANDER", "고객"], 0))
        i_col = c3.selectbox("품목 ITEM 열", [none] + cols, index=guess(["ITEM", "품목"], 0))

        if st.button("일괄 변환 실행", type="primary"):
            out, bar = [], st.progress(0.0)
            n = len(df_in)
            for i, row in enumerate(df_in.itertuples(index=False)):
                rowd = dict(zip(cols, row))
                val = lambda c: "" if c == none or pd.isna(rowd[c]) else str(rowd[c]).strip()
                r = run_match(matcher, val(d_col), val(i_col), val(g_col), ignore_case, 3)
                second = r["top"][1]["사내 규격(SPEC)"] if len(r["top"]) > 1 else ""
                out.append({
                    "사내 규격약호": r["Best_Match_SPEC"] or "매칭없음",
                    "사내 HITEM": r["Matched_SPEC_HITEM"],
                    "SPECBODY": r["Matched_SPECBODY"],
                    "일치율": f"{r['Match_Ratio']:.1%}",
                    "점수": r["Score"],
                    "동점수": r["Tie_Count"],
                    "차순위 후보": second,
                    "비교 텍스트": r["Used_Target_Text"],
                    "매칭 근거": r["Source_Type"],
                })
                if i % 10 == 0 or i == n - 1:
                    bar.progress((i + 1) / max(n, 1), text=f"{i + 1}/{n}")
            df_out = pd.concat([df_in.reset_index(drop=True), pd.DataFrame(out)], axis=1)

            ok = (df_out["사내 규격약호"] != "매칭없음").sum()
            st.success(f"완료: {n}건 중 {ok}건 매칭 ({ok / max(n, 1):.1%})")
            st.dataframe(df_out, width="stretch", hide_index=True)

            buf = io.BytesIO()
            df_out.to_excel(buf, index=False)
            st.download_button("결과 엑셀 다운로드", buf.getvalue(), file_name="규격매칭_결과.xlsx",
                               mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

# ----------------------------------------------------------------------
# 설명
# ----------------------------------------------------------------------
with tab_help:
    st.markdown("""
### 매칭 흐름 (고객사데이터추출.ipynb 로직과 동일)
1. **전처리** – 고객사 규격 문자열에서 도금량(`GI60/60`, `EG47/47`, `Z275` 등)과 치수(`1.2x1250`)를 제거
2. **비교 텍스트 생성** – 원본 / 앞자리 0 제거(`DC004`→`DC4`) / 공백 제거 / 공백·특수기호 제거 등 최대 6가지 변형
3. **1차 필터** – 사내 규격의 숫자(강도 등)가 입력에 모두 포함되고, 길이·알파벳 조건을 만족하는 규격만 남김
4. **텍스트 점수** – 가장 긴 일치 구간 ×100, 부가 일치 ×10, 완전일치·첫 글자 일치 보너스 등
5. **가산점**
   - **HITEM 가산** (`PRKD.csv`): 고객사 품목(CR, PO, GI…)과 사내 품종(NCC, NCP, GCI…)의 연관 점수
   - **고객사 가산** (`DEMANDER.csv`): 고객사가 주로 쓰는 규격 체계(VW, EN, GM…)에 대한 점수
6. **최고 점수 규격 채택** – 동점이면 `동점수`로 표시

### 기준 데이터
| 파일 | 내용 |
|---|---|
| `SPEC1.csv` | 사내 규격 마스터 (HITEM, SPECBODY, SPEC) |
| `PRKD.csv` | 고객사 품목 → 사내 품종 점수 |
| `DEMANDER.csv` | 고객사 → 규격체계 점수 |

기준 CSV를 수정하면 사이드바의 **🔄 데이터 다시 읽기**를 누르세요. 원본 폴더의 파일은 읽기만 하며 변경하지 않습니다.
""")
