"""Configuration for Daily Radar briefing system.

All feeds, search queries, and blogger IDs are verified public endpoints.
No secrets or API keys belong in this file.
"""

from urllib.parse import quote

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)

REQUEST_TIMEOUT = 12
BILIBILI_SLEEP_SEC = 0.25
BLOGGER_RECENT_HOURS = 26
NEWS_RECENT_HOURS = 30
MAX_VIDEOS_PER_BLOGGER = 6


def _google_news_rss(query: str, zh: bool = True) -> str:
    encoded = quote(query, safe="")
    if zh:
        return f"https://news.google.com/rss/search?q={encoded}&hl=zh-CN&gl=CN&ceid=CN:zh-Hans"
    return f"https://news.google.com/rss/search?q={encoded}&hl=en-US&gl=US&ceid=US:en"


# 1. Maritime / Ro-Ro / Auto Export / Freight & Carriers
MARITIME_FEEDS = [
    {"name": "Splash247", "url": "https://splash247.com/feed/", "bucket": "global", "limit": 10},
    {"name": "gCaptain", "url": "https://gcaptain.com/feed/", "bucket": "global", "limit": 10},
    {"name": "Seatrade Maritime", "url": "https://www.seatrade-maritime.com/rss.xml", "bucket": "global", "limit": 10},
    {"name": "The Loadstar", "url": "https://theloadstar.com/feed/", "bucket": "freight", "limit": 10},
    {"name": "Container News", "url": "https://container-news.com/feed/", "bucket": "freight", "limit": 10},
    {
        "name": "Google新闻·滚装船与汽车出口",
        "url": _google_news_rss("滚装船 OR 汽车出口 海运 OR 汽车滚装船 OR PCTC", zh=True),
        "bucket": "roro_auto",
        "limit": 12,
    },
    {
        "name": "Google新闻·汽车出海",
        "url": _google_news_rss("中国汽车出口 OR 汽车出海 OR 比亚迪 滚装船 OR 奇瑞 出口", zh=True),
        "bucket": "roro_auto",
        "limit": 12,
    },
    {
        "name": "Google新闻·货代与船公司",
        "url": _google_news_rss("货代 OR 集装箱运价 OR SCFI OR 马士基 OR 赫伯罗特 OR 中远海运 OR 达飞 OR 地中海航运", zh=True),
        "bucket": "freight",
        "limit": 12,
    },
    {
        "name": "Google News·Car Carrier/Ro-Ro",
        "url": _google_news_rss('"car carrier" OR "Ro-Ro" OR "PCTC" shipping', zh=False),
        "bucket": "roro_auto",
        "limit": 10,
    },
]

# 2. Hot-lists (Douyin, Weibo, Bilibili)
HOTLIST_SOURCES = {
    "douyin": {
        "primary": "https://www.iesdouyin.com/web/api/v2/hotsearch/billboard/word/",
        "fallback": "https://newsnow.busiyi.world/api/s?id=douyin",
        "limit": 20,
    },
    "weibo": {
        "primary": "https://weibo.com/ajax/side/hotSearch",
        "fallback": "https://newsnow.busiyi.world/api/s?id=weibo",
        "limit": 20,
    },
}

# 3. Vertical Feeds (Finance, Politics, AI/Tech)
VERTICAL_FEEDS = {
    "wscn_lives": {
        "name": "华尔街见闻快讯",
        "url": "https://api-one-wscn.awtmt.com/apiv1/content/lives?channel=global-channel&limit=25",
    },
    "wscn_articles": {
        "name": "华尔街见闻深度",
        "url": "https://api-one-wscn.awtmt.com/apiv1/content/information-flow?channel=global&accept=article&limit=15",
    },
    "newsnow": [
        {"id": "cls-telegraph", "name": "财联社电报", "category": "finance", "limit": 18},
        {"id": "cls-depth", "name": "财联社深度", "category": "finance", "limit": 12},
        {"id": "gelonghui", "name": "格隆汇", "category": "finance", "limit": 14},
        {"id": "jin10", "name": "金十数据", "category": "finance", "limit": 14},
        {"id": "mktnews-flash", "name": "MKTNews快讯", "category": "finance", "limit": 16},
        {"id": "wallstreetcn-news", "name": "华尔街见闻资讯", "category": "finance", "limit": 16},
        {"id": "zaobao", "name": "联合早报", "category": "politics", "limit": 15},
        {"id": "thepaper", "name": "澎湃新闻", "category": "politics", "limit": 14},
        {"id": "cankaoxiaoxi", "name": "参考消息", "category": "politics", "limit": 14},
        {"id": "ifeng", "name": "凤凰热点", "category": "politics", "limit": 12},
        {"id": "sputniknewscn", "name": "卫星通讯社", "category": "politics", "limit": 14},
        {"id": "ithome", "name": "IT之家", "category": "ai_tech", "limit": 15},
        {"id": "solidot", "name": "Solidot科技", "category": "ai_tech", "limit": 14},
    ],
    "rss": [
        {
            "name": "Google新闻·宏观财经",
            "url": _google_news_rss("宏观经济 OR 央行 OR 汇率 OR 人民币 OR 外贸出口 OR 美债 OR 黄金", zh=True),
            "category": "finance",
            "limit": 10,
        },
        {
            "name": "Google新闻·关税外贸与美联储",
            "url": _google_news_rss("关税 OR 贸易战 OR 进出口 OR 美联储 OR 降息", zh=True),
            "category": "finance",
            "limit": 10,
        },
        {"name": "FT中文网", "url": "https://www.ftchinese.com/rss/news", "category": "finance", "limit": 10},
        {
            "name": "Google新闻·时政国际",
            "url": _google_news_rss("中美关系 OR 国际局势 OR 地缘政治", zh=True),
            "category": "politics",
            "limit": 10,
        },
        {"name": "BBC中文", "url": "https://feeds.bbci.co.uk/zhongwen/simp/rss.xml", "category": "politics", "limit": 10},
        {"name": "德国之声DW中文", "url": "https://rss.dw.com/xml/rss-chi-all", "category": "politics", "limit": 10},
        {"name": "法广RFI中文", "url": "https://www.rfi.fr/cn/rss", "category": "politics", "limit": 10},
        {"name": "纽约时报中文网", "url": "https://cn.nytimes.com/rss/", "category": "politics", "limit": 10},
        {"name": "量子位", "url": "https://www.qbitai.com/feed", "category": "ai_tech", "limit": 10},
        {
            "name": "Google新闻·AI",
            "url": _google_news_rss("AI大模型 OR DeepSeek OR OpenAI", zh=True),
            "category": "ai_tech",
            "limit": 10,
        },
        {
            "name": "Google新闻·芯片算力与Agent",
            "url": _google_news_rss("英伟达 OR 算力芯片 OR AI Agent OR Claude OR Gemini", zh=True),
            "category": "ai_tech",
            "limit": 10,
        },
        {"name": "TechCrunch AI", "url": "https://techcrunch.com/category/artificial-intelligence/feed/", "category": "ai_tech", "limit": 10},
        {"name": "The Verge AI", "url": "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml", "category": "ai_tech", "limit": 10},
        {"name": "Ars Technica", "url": "https://feeds.arstechnica.com/arstechnica/technology-lab", "category": "ai_tech", "limit": 10},
        {"name": "MIT Technology Review", "url": "https://www.technologyreview.com/feed/", "category": "ai_tech", "limit": 10},
        {"name": "Hacker News", "url": "https://hnrss.org/frontpage?count=15", "category": "ai_tech", "limit": 12},
    ],
}

# 4. Curated Bloggers (verified UIDs / channel IDs)
BILIBILI_BLOGGERS = [
    # 财经金融
    {"name": "珍大户", "mid": 355327690, "category": "财经金融"},
    {"name": "张捷财经观察", "mid": 1955809864, "category": "财经金融"},
    {"name": "淘沙博士", "mid": 289706107, "category": "财经金融"},
    {"name": "毒舌的南瓜", "mid": 43219807, "category": "财经金融"},
    {"name": "金融民工吉胖子", "mid": 301342726, "category": "财经金融"},
    {"name": "财经丸子妹", "mid": 411182885, "category": "财经金融"},
    {"name": "吾心心心", "mid": 31816908, "category": "财经金融"},
    # 时政国际
    {"name": "高志凯频道", "mid": 686491999, "category": "时政国际"},
    {"name": "陈平眉山论剑", "mid": 526559715, "category": "时政国际"},
    {"name": "孰可司", "mid": 21587273, "category": "时政国际"},
    {"name": "李梓硕在印度", "mid": 5621343, "category": "时政国际"},
    {"name": "金灿荣教授", "mid": 1488338933, "category": "时政国际"},
    {"name": "李淼的日本观察", "mid": 395908854, "category": "时政国际"},
    # AI科技
    {"name": "王一快", "mid": 46394862, "category": "AI科技"},
    {"name": "爱研究的杨师兄", "mid": 317623716, "category": "AI科技"},
    {"name": "在下小苏", "mid": 350632501, "category": "AI科技"},
    {"name": "短的发布会", "mid": 287795639, "category": "AI科技"},
    {"name": "影视飓风", "mid": 946974, "category": "AI科技"},
    {"name": "科技美学", "mid": 3766866, "category": "AI科技"},
    # 汽车出海 / 外贸 / 气象
    {"name": "向北不断电", "mid": 15810618, "category": "汽车出海"},
    {"name": "AmyRui-是小芮啊", "mid": 1679154080, "category": "外贸"},
    {"name": "中气爱", "mid": 547072854, "category": "航运气象"},
]

YOUTUBE_BLOGGERS = [
    {"name": "金融民工吉胖子", "channel_id": "UCLwPgZu1xkkZSEKfI6JDhlQ", "category": "财经金融"},
]

WEB_BLOGGERS = [
    {
        "name": "口罩哥研报60秒",
        "query": "口罩哥研报60秒",
        "category": "财经AI研报",
        "platform": "研报图文同步",
    },
]

# DeepSeek API config (endpoint + model only; key loaded from env)
DEEPSEEK_API_URL = "https://api.deepseek.com/chat/completions"
DEEPSEEK_MODEL = "deepseek-chat"
DEEPSEEK_MAX_TOKENS = 8192
DEEPSEEK_TEMPERATURE = 0.2

# Video transcript cascade: Route A (ASR) -> Route B (Bilibili official sub) -> Metadata
MAX_TRANSCRIBE_VIDEOS = 25
MAX_TRANSCRIBE_DURATION_SEC = 2400
TRANSCRIPT_MAX_CHARS = 6000
GROQ_ASR_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
GROQ_ASR_MODEL = "whisper-large-v3-turbo"
SILICONFLOW_ASR_URL = "https://api.siliconflow.cn/v1/audio/transcriptions"
SILICONFLOW_ASR_MODEL = "FunAudioLLM/SenseVoiceSmall"
