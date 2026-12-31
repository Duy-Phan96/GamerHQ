FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt requirements.lock requirements-skills.lock .env.example ./
RUN pip install --no-cache-dir --requirement requirements.lock \
    && pip check \
    && groupadd --gid 10001 gamerhq \
    && useradd --create-home --uid 10001 --gid 10001 gamerhq

RUN pip install --no-cache-dir --no-deps --requirement requirements-skills.lock \
    && pip check

# Copy only reviewed application sources; local runtime/private files stay out.
COPY --chown=gamerhq:gamerhq bot.py config.py release_info.py VERSION CHANGELOG.md ./
ARG VCS_REF=unknown
RUN printf '%s\n' "$VCS_REF" > /app/BUILD_COMMIT
COPY --chown=gamerhq:gamerhq cogs/ ./cogs/
COPY --chown=gamerhq:gamerhq skill_runtime/ ./skill_runtime/
COPY --chown=gamerhq:gamerhq hosts/ ./hosts/
COPY --chown=gamerhq:gamerhq skills/ ./skills/
COPY --chown=gamerhq:gamerhq services/ ./services/
COPY --chown=gamerhq:gamerhq database/ ./database/
COPY --chown=gamerhq:gamerhq tools/ ./tools/
COPY --chown=gamerhq:gamerhq data/games_seed.json data/game_catalog_expansion.json ./data/
COPY --chown=gamerhq:gamerhq data/release_announcements/ ./data/release_announcements/
COPY --chown=gamerhq:gamerhq data/bot_posts/ ./data/bot_posts/
COPY --chown=gamerhq:gamerhq data/guides/ ./data/guides/
COPY --chown=gamerhq:gamerhq data/faq/ ./data/faq/
COPY --chown=gamerhq:gamerhq data/translations/ ./data/translations/
COPY --chown=gamerhq:gamerhq data/support/ ./data/support/
COPY --chown=gamerhq:gamerhq data/monsters/ ./data/monsters/
COPY --chown=gamerhq:gamerhq data/coin_and_dice/ ./data/coin_and_dice/
USER gamerhq

HEALTHCHECK --interval=30s --timeout=10s --start-period=120s --retries=3 \
    CMD ["python", "-m", "tools.container_health"]

CMD ["python", "bot.py"]
