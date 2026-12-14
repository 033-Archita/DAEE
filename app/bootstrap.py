"""Explicit application wiring, kept separate from business logic."""

from __future__ import annotations

from dataclasses import dataclass

from app.config import Settings
from app.email.smtp import SmtpSender
from app.news.researcher import NewsResearcher
from app.research.researcher import TopicResearcher
from app.research.search import TavilySearchProvider
from app.story.generator import StoryGenerator
from app.llm.providers import cloudflare, gemini, mistral, openrouter
from app.llm.router import LLMRouter
from app.memory.health import ProviderHealthRepository
from app.memory.mongo import MongoRepository
from app.orchestration.daily_run import DailyRunService
from app.topics.generator import TopicGenerator
from app.topics.repository import TopicRepository


@dataclass(frozen=True)
class ApplicationServices:
    store: MongoRepository
    topics: TopicRepository
    topic_generator: TopicGenerator
    daily_runs: DailyRunService
    topic_researcher: TopicResearcher
    news_researcher: NewsResearcher
    story_generator: StoryGenerator
    llm: LLMRouter
    email_sender: SmtpSender


def build_services(settings: Settings) -> ApplicationServices:
    """Connect MongoDB Atlas and assemble services from configuration."""
    store = MongoRepository(settings.mongo_uri, settings.mongo_database)
    store.connect()
    providers = {
        "gemini": gemini(settings.gemini_api_key, settings.gemini_model, timeout_seconds=settings.gemini_timeout_seconds),
        "cloudflare": cloudflare(settings.cloudflare_account_id, settings.cloudflare_api_token, settings.cloudflare_model),
        "openrouter": openrouter(settings.openrouter_api_key, settings.openrouter_model),
        "mistral": mistral(settings.mistral_api_key, settings.mistral_model),
    }
    router = LLMRouter(providers, settings.llm_provider_order, ProviderHealthRepository(store))
    topics = TopicRepository(store)
    search = TavilySearchProvider(settings.tavily_api_key)
    return ApplicationServices(
        store=store,
        topics=topics,
        topic_generator=TopicGenerator(router, topics, pool_size=settings.pool_size, low_watermark=settings.low_watermark),
        daily_runs=DailyRunService(store, topics),
        topic_researcher=TopicResearcher(search, router, max_results=settings.tavily_max_results),
        news_researcher=NewsResearcher(search, router, max_results=settings.tavily_max_results),
        story_generator=StoryGenerator(router),
        llm=router,
        email_sender=SmtpSender(user=settings.gmail_user, app_password=settings.gmail_app_password, recipient=settings.gmail_recipient),
    )
