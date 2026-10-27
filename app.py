"""Streamlit 진입점.

uv run streamlit run app.py --server.address localhost

[처음 보는 사람을 위한 설명]
Streamlit 웹 화면의 시작 파일. st.navigation으로 왼쪽 메뉴에 페이지 두 개를 등록하고,
고른 페이지 파일(views/viewer.py 또는 views/playground.py)을 실행한다.
실행하면 터미널에 나오는 주소(기본 http://localhost:8501)를 브라우저에서 연다.
"""

import streamlit as st

st.set_page_config(page_title="문서 파싱·추출", layout="wide")
st.navigation([
    st.Page("views/viewer.py", title="파싱·추출 확인", icon="📄", default=True),
    st.Page("views/playground.py", title="실험 플레이그라운드", icon="🧪", url_path="lab"),
]).run()
