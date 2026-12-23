"""
Tests for FastAPI application lifespan and EmbeddingService startup preloading.
"""

import logging
import threading
from unittest.mock import patch

import pytest

from app.main import app, configure_logging, lifespan
from app.services.embedding_service import (
    ModelLoadError,
    embedding_service as singleton_embedding_service,
)


@pytest.mark.asyncio
async def test_lifespan_initializes_embedding_service_in_worker_thread() -> None:
    """
    Verify that the FastAPI lifespan context manager initializes the singleton
    EmbeddingService in a background worker thread and stores it on app.state.
    """
    main_thread_id = threading.get_ident()
    caller_thread_ids: list[int] = []

    def fake_initialize() -> None:
        caller_thread_ids.append(threading.get_ident())

    with patch.object(singleton_embedding_service, "initialize", side_effect=fake_initialize) as mock_init:
        async with lifespan(app):
            assert app.state.embedding_service is singleton_embedding_service

    mock_init.assert_called_once()
    assert len(caller_thread_ids) == 1
    assert caller_thread_ids[0] != main_thread_id


@pytest.mark.asyncio
async def test_lifespan_reraises_on_embedding_initialization_failure(caplog: pytest.LogCaptureFixture) -> None:
    """
    Verify that if EmbeddingService.initialize() fails during startup, the error
    is logged and re-raised so the application does not start in a broken state.
    """
    with patch.object(
        singleton_embedding_service,
        "initialize",
        side_effect=ModelLoadError("simulated model load failure"),
    ):
        with pytest.raises(ModelLoadError, match="simulated model load failure"):
            async with lifespan(app):
                pass

    assert any(
        "Failed to initialize EmbeddingService during startup" in record.message
        for record in caplog.records
    )


@pytest.mark.asyncio
async def test_lifespan_logs_startup_and_shutdown_at_info(caplog: pytest.LogCaptureFixture) -> None:
    """
    Verify that configure_logging() sets INFO level for application loggers
    while preserving propagation, and lifespan emits startup/shutdown INFO logs.
    """
    configure_logging()
    api_logger = logging.getLogger("resumematch.api")
    assert api_logger.getEffectiveLevel() <= logging.INFO
    assert api_logger.propagate is True

    with caplog.at_level(logging.INFO, logger="resumematch.api"):
        with patch.object(singleton_embedding_service, "initialize"):
            async with lifespan(app):
                pass

    messages = [r.message for r in caplog.records]
    assert any("EmbeddingService initialized successfully" in m for m in messages)
    assert any("Shutting down ResumeMatch API." in m for m in messages)
