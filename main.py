from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel
import time, hashlib, hmac, base64, requests, sqlite3, os
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta
import google.generativeai as genai

app = FastAPI()
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

# ⚠️ 여기에 API 키 6개를 다시 입력하세요
NAVER_API_URL = "https://api.naver.com"
import os
# ... 기존 import문 ...

# 💡 하드코딩된 API 키를 삭제하고 환경 변수에서 가져오도록 수정
NAVER_API_URL = "https://api.naver.com"
CUSTOMER_ID = os.environ.get("4438312")
API_KEY = os.environ.get("01000000000fc6a0a2f369bddc3342e81f6cea0ac4ffd9be04e6aa3ed51c33555dd4527a73")
SECRET_KEY = os.environ.get("AQAAAAAPxqCi82m93DNC6B9s6grETvS8X4FM8NUk/AwYCGeklA==")
DATALAB_CLIENT_ID = os.environ.get("Me8UB8g8EvqX4_AUk3G3")
DATALAB_CLIENT_SECRET = os.environ.get("85w8pzZZZB")
GEMINI_API_KEY = os.environ.get("AQ.Ab8RN6K0Fw4gDxBpRr5RZm8Eoy4ZVMG9XFp3b9Thc3egjIhXtw")

genai.configure(api_key=GEMINI_API_KEY)
# ... 나머지 코드는 동일 ...

genai.configure(api_key=GEMINI_API_KEY)

def init_db():
    conn = sqlite3.connect("keyword_history.db")
    cursor = conn.cursor()
    cursor.execute("CREATE TABLE IF NOT EXISTS search_history (id INTEGER PRIMARY KEY AUTOINCREMENT, platform TEXT, keyword TEXT, search_date TEXT)")
    conn.commit()
    conn.close()
init_db()

def save_search_history(platform: str, keyword: str):
    conn = sqlite3.connect("keyword_history.db")
    cursor = conn.cursor()
    cursor.execute("INSERT INTO search_history (platform, keyword, search_date) VALUES (?, ?, ?)", (platform, keyword, datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
    conn.commit()
    conn.close()

def generate_signature(timestamp, method, path):
    message = f"{timestamp}.{method.upper()}.{path}"
    return base64.b64encode(hmac.new(SECRET_KEY.encode("utf-8"), message.encode("utf-8"), hashlib.sha256).digest()).decode("utf-8")

def get_naver_headers(method, path):
    ts = str(int(time.time() * 1000))
    return {"X-Timestamp": ts, "X-API-KEY": API_KEY, "X-Customer": str(CUSTOMER_ID), "X-Signature": generate_signature(ts, method, path), "Accept": "application/json", "Content-Type": "application/json"}

def parse_cnt(val):
    if isinstance(val, str) and "<" in val:
        return 10
    try:
        return int(val)
    except:
        return 0

@app.get("/")
async def serve_index():
    if os.path.exists("index.html"):
        return FileResponse("index.html")
    return {"message": "index.html 파일을 찾을 수 없습니다."}

@app.get("/api/search")
async def search_keyword(platform: str, keyword: str):
    keyword = keyword.strip()
    save_search_history(platform, keyword)
    path = "/keywordstool"
    api_keyword = keyword.replace(" ", "")
    res = requests.get(NAVER_API_URL + path, headers=get_naver_headers("GET", path), params={"hintKeywords": api_keyword, "showDetail": "1"}).json()
    if "keywordList" in res and res["keywordList"]:
        m = res["keywordList"][0]
        return {"keyword": keyword, "monthly_pc_search": parse_cnt(m.get("monthlyPcQcCnt", 0)), "monthly_mobile_search": parse_cnt(m.get("monthlyMobileQcCnt", 0))}
    raise HTTPException(status_code=404, detail="검색 결과를 찾을 수 없습니다. (띄어쓰기를 다르게 해보세요)")

@app.get("/api/datalab")
async def get_datalab(keyword: str):
    keyword = keyword.strip()
    h = {"X-Naver-Client-Id": DATALAB_CLIENT_ID, "X-Naver-Client-Secret": DATALAB_CLIENT_SECRET, "Content-Type": "application/json"}
    keywords_list = [keyword]
    if " " in keyword: keywords_list.append(keyword.replace(" ", ""))
    body = {"startDate": (datetime.now()-timedelta(365)).strftime("%Y-%m-%d"), "endDate": datetime.now().strftime("%Y-%m-%d"), "timeUnit": "date", "keywordGroups": [{"groupName": keyword, "keywords": keywords_list}]}
    return requests.post("https://openapi.naver.com/v1/datalab/search", headers=h, json=body).json()

@app.get("/api/trending")
async def get_trending():
    res = requests.get("https://news.google.com/rss?hl=ko&gl=KR&ceid=KR:ko")
    root = ET.fromstring(res.text)
    return [{"rank": i+1, "keyword": item.find('title').text.rsplit(' - ', 1)[0], "link": item.find('link').text} for i, item in enumerate(root.findall('.//channel/item')[:10])]

@app.get("/api/history")
async def get_history():
    conn = sqlite3.connect("keyword_history.db")
    rows = conn.cursor().execute("SELECT keyword, search_date FROM search_history ORDER BY id DESC LIMIT 10").fetchall()
    conn.close()
    return [{"keyword": r[0], "date": r[1]} for r in rows]

def get_real_places(keyword: str):
    url = "https://openapi.naver.com/v1/search/local.json"
    headers = {"X-Naver-Client-Id": DATALAB_CLIENT_ID, "X-Naver-Client-Secret": DATALAB_CLIENT_SECRET}
    params = {"query": keyword, "display": 5}
    try:
        res = requests.get(url, headers=headers, params=params)
        if res.status_code == 200:
            places = []
            for item in res.json().get("items", []):
                title = item['title'].replace('<b>', '').replace('</b>', '').replace('&amp;', '&')
                places.append(f"- {title} ({item.get('category', '매장')})")
            return places
    except: pass
    return []

class BlogRequest(BaseModel):
    keyword: str
    style_text: str = ""

@app.post("/api/generate_blog")
async def generate_blog(req: BlogRequest):
    try:
        available_models = [m.name for m in genai.list_models() if 'generateContent' in m.supported_generation_methods]
        target_model = next((name for name in available_models if 'flash' in name.lower()), None)
        
        if not target_model and available_models:
            target_model = available_models[0]
            
        if not target_model: 
            raise Exception("사용 가능한 Gemini 모델을 찾을 수 없습니다. 구글 API 상태를 확인하세요.")
            
        model = genai.GenerativeModel(target_model)
        
        # 💡 핵심 로직: 네이버 지역 검색을 통해 장소가 나오는지 먼저 확인합니다.
        real_places = get_real_places(req.keyword)
        
        if real_places:
            # 📌 장소 추천형 키워드일 때 (맛집, 핫플 등)
            places_str = "\n".join(real_places)
            prompt = f"""너는 트렌드를 분석해서 최고의 장소만 큐레이션해주는 핫플 전문 파워블로거야.
오늘의 주제는 '{req.keyword}'(이)야. 네이버 데이터로 찾은 실제 추천 장소 리스트를 바탕으로 방문객들이 가보고 싶게 만드는 매력적인 블로그 글을 써줘.

[특별 미션: 반드시 아래의 '실제 매장 정보'를 활용하여 글을 작성해! 가상의 상호를 지어내지 마!]
{places_str}
"""
        else:
            # 📌 일반 정보성 키워드일 때 (노하우, 팁, 지식 등)
            prompt = f"""너는 사람들에게 가장 실용적이고 유용한 정보를 알기 쉽게 전달해주는 정보성 파워블로거야.
오늘의 주제는 '{req.keyword}'(이)야. 이 키워드는 장소 추천이 아니라 '알찬 정보와 노하우'를 전달하는 것이 핵심이야.

[특별 미션: 억지로 TOP 5 매장을 찾거나 상호명을 지어내지 마! 독자들이 '{req.keyword}'에 대해 궁금해할 만한 핵심 정보, 해결책, 꿀팁을 가독성 좋게(소제목, 글머리 기호 활용) 정리해서 완벽한 정보성 포스팅을 작성해줘.]
"""

        if req.style_text.strip(): 
            prompt += f"\n\n[말투 및 스타일 복사]:\n{req.style_text}"
        
        res = model.generate_content(prompt)
        return {"blog_content": res.text}
    except Exception as e: 
        raise HTTPException(status_code=500, detail=str(e))