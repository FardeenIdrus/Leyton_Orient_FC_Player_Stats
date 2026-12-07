"""SQLAlchemy ORM models. Source of truth for the database schema.

Phase 3 defines the four tables we can populate now: players, player_season_metrics,
wage_framework, identity_profiles. The downstream tables (valuations, archetypes,
shortlists) are added in their own phases, when their columns are known.

The per-90 metric columns mirror the processed table from Phase 2 one-to-one.
"""

from __future__ import annotations

import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# The per-90 rate columns, in the same order Phase 2 produces them.
PER90_COLUMNS = [
    "goals_p90", "np_goals_p90", "xg_p90", "np_xg_p90", "shots_p90",
    "assists_p90", "xa_p90", "key_passes_p90",
    "passes_p90", "passes_completed_p90", "progressive_passes_p90",
    "passes_into_final_third_p90", "passes_into_box_p90",
    "dribbles_p90", "dribbles_completed_p90", "carries_p90", "progressive_carries_p90",
    "pressures_p90", "tackles_p90", "interceptions_p90", "blocks_p90",
    "clearances_p90", "ball_recoveries_p90", "gk_saves_p90",
]

# Season totals kept on the row for readability.
TOTAL_COLUMNS = ["goals", "np_goals", "assists", "shots", "xg", "np_xg", "xa"]


class Base(DeclarativeBase):
    pass


class Player(Base):
    """One row per player (identity). Bio facts fill in from line-ups + Transfermarkt."""

    __tablename__ = "players"

    player_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    player_name: Mapped[str] = mapped_column(String)
    nationality: Mapped[str | None] = mapped_column(String, nullable=True)
    birth_date: Mapped[datetime.date | None] = mapped_column(Date, nullable=True)
    # From the Transfermarkt squad pages, attached during the valuation match.
    foot: Mapped[str | None] = mapped_column(String, nullable=True)
    contract_until: Mapped[datetime.date | None] = mapped_column(Date, nullable=True)
    height_cm: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Transfermarkt's own player id, for deep links to the player's TM profile.
    tm_player_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


class PlayerLoan(Base):
    """A player at a club ON LOAN, with his parent club and when the loan ends.

    Scraped from Transfermarkt's per-club loan page, which is the only source that has
    it: Impect is an event-data provider and carries no registration data at all (25 API
    endpoints, none about contracts or transfers). Impect CAN say a player turned out for
    two clubs in one season -- 196 did in 25/26 -- but cannot distinguish a loan from a
    permanent transfer, and misses a season-long loan entirely.

    Rows are loans IN, read per club. Within the leagues we cover that also yields loans
    OUT by inference: a player loaned from A to B appears on B's page naming A. A player
    loaned to a league we do not scrape is not captured.

    `loan_ends` is the January window's whole point: it separates a player who is
    returning to his parent club in the summer from one who is available now.
    """

    __tablename__ = "player_loans"
    __table_args__ = (
        UniqueConstraint("tm_player_id", "club_name", "season_id", name="uq_player_loan"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # Nullable: the loan page is scraped BEFORE identity matching, so the row is kept on
    # its Transfermarkt id and linked to our player_id afterwards. A loan we cannot yet
    # match is still a true fact about the club.
    player_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    tm_player_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    player_name: Mapped[str] = mapped_column(String)
    club_name: Mapped[str] = mapped_column(String, index=True)
    parent_club: Mapped[str | None] = mapped_column(String, nullable=True)
    competition_id: Mapped[int] = mapped_column(Integer, index=True)
    season_id: Mapped[int] = mapped_column(Integer, index=True)
    loan_ends: Mapped[datetime.date | None] = mapped_column(Date, nullable=True)
    scraped_at: Mapped[datetime.datetime] = mapped_column(DateTime, default=datetime.datetime.now)


class PlayerPositionShare(Base):
    """How a player's minutes split across position groups, in one league season.

    Impect reports one row per player per position, so the split is a fact we already
    hold and were discarding at aggregation. It matters because the platform assigns ONE
    position group per player-season (the group he played most) and scores him against
    that group's peers -- true for most players, thin for a utility player. Measured on
    the live files, 668 of 6,575 rankable player-seasons (10.2%) are assigned a group
    holding under half their minutes, and 219 (3.3%) under 40%.

    Storing the split lets a report say so instead of presenting one label as the whole
    truth. It is DISPLAY data: nothing here feeds scoring or the ranking.
    """

    __tablename__ = "player_position_shares"
    __table_args__ = (
        UniqueConstraint("player_id", "competition_id", "season_id", "position_group",
                         name="uq_position_share"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    player_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("players.player_id"),
                                           index=True)
    competition_id: Mapped[int] = mapped_column(Integer, index=True)
    season_id: Mapped[int] = mapped_column(Integer, index=True)
    position_group: Mapped[str] = mapped_column(String)
    minutes: Mapped[float] = mapped_column(Float)
    # Fraction of the player's minutes in this league season, 0-1. Sums to 1 per player.
    share: Mapped[float] = mapped_column(Float)
    # Goals and assists earned WHILE IN THIS POSITION. Nullable because an older load, or
    # a source without them, leaves them unknown rather than zero -- 0 would read as "he
    # scored none here", which is a different claim from "we do not know".
    #
    # These do NOT change any score. A player's metrics stay whole-season across every
    # position he played; splitting them was considered and rejected (it would have
    # stripped 23% of all goals and assists out of players' profiles). They exist so the
    # report can say WHERE the output came from while the profile stays whole.
    goals: Mapped[float | None] = mapped_column(Float, nullable=True)
    assists: Mapped[float | None] = mapped_column(Float, nullable=True)


class PlayerSeasonMetric(Base):
    """One row per player per league season (the Phase 2 output, in the database)."""

    __tablename__ = "player_season_metrics"
    __table_args__ = (
        UniqueConstraint("player_id", "competition_id", "season_id", name="uq_player_competition_season"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    player_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("players.player_id"), index=True)

    competition_id: Mapped[int] = mapped_column(Integer, index=True)
    competition_name: Mapped[str] = mapped_column(String)
    season_id: Mapped[int] = mapped_column(Integer)
    season_name: Mapped[str] = mapped_column(String)

    player_name: Mapped[str] = mapped_column(String)
    team_name: Mapped[str] = mapped_column(String)
    position_group: Mapped[str] = mapped_column(String, index=True)
    dominant_position_id: Mapped[int] = mapped_column(Integer)

    minutes: Mapped[float] = mapped_column(Float)
    matches_played: Mapped[int] = mapped_column(Integer)
    rankable: Mapped[bool] = mapped_column(Boolean, index=True)

    # Season totals.
    goals: Mapped[float] = mapped_column(Float)
    np_goals: Mapped[float] = mapped_column(Float)
    assists: Mapped[float] = mapped_column(Float)
    shots: Mapped[float] = mapped_column(Float)
    xg: Mapped[float] = mapped_column(Float)
    np_xg: Mapped[float] = mapped_column(Float)
    xa: Mapped[float] = mapped_column(Float)

    # Per-90 rates.
    goals_p90: Mapped[float] = mapped_column(Float)
    np_goals_p90: Mapped[float] = mapped_column(Float)
    xg_p90: Mapped[float] = mapped_column(Float)
    np_xg_p90: Mapped[float] = mapped_column(Float)
    shots_p90: Mapped[float] = mapped_column(Float)
    assists_p90: Mapped[float] = mapped_column(Float)
    xa_p90: Mapped[float] = mapped_column(Float)
    key_passes_p90: Mapped[float] = mapped_column(Float)
    passes_p90: Mapped[float] = mapped_column(Float)
    passes_completed_p90: Mapped[float] = mapped_column(Float)
    progressive_passes_p90: Mapped[float] = mapped_column(Float)
    passes_into_final_third_p90: Mapped[float] = mapped_column(Float)
    passes_into_box_p90: Mapped[float] = mapped_column(Float)
    dribbles_p90: Mapped[float] = mapped_column(Float)
    dribbles_completed_p90: Mapped[float] = mapped_column(Float)
    carries_p90: Mapped[float] = mapped_column(Float)
    progressive_carries_p90: Mapped[float] = mapped_column(Float)
    pressures_p90: Mapped[float] = mapped_column(Float)
    tackles_p90: Mapped[float] = mapped_column(Float)
    interceptions_p90: Mapped[float] = mapped_column(Float)
    blocks_p90: Mapped[float] = mapped_column(Float)
    clearances_p90: Mapped[float] = mapped_column(Float)
    ball_recoveries_p90: Mapped[float] = mapped_column(Float)
    gk_saves_p90: Mapped[float] = mapped_column(Float)

    # Ratios and goalkeeper extras (nullable where undefined, e.g. no dribbles attempted).
    pass_completion_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    dribble_success_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    goals_conceded: Mapped[int] = mapped_column(Integer)
    save_pct: Mapped[float | None] = mapped_column(Float, nullable=True)


class WageFramework(Base):
    """LOFC affordability: a weekly wage ceiling per position group and age band.

    A constructed, documented stand-in (not an official club document). See the
    notes column and docs/methodology.md for provenance.
    """

    __tablename__ = "wage_framework"
    __table_args__ = (
        UniqueConstraint("position_group", "age_band", name="uq_position_age_band"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    position_group: Mapped[str] = mapped_column(String, index=True)
    age_band: Mapped[str] = mapped_column(String)
    weekly_wage_ceiling_gbp: Mapped[int] = mapped_column(Integer)
    notes: Mapped[str | None] = mapped_column(String, nullable=True)


class IdentityProfile(Base):
    """What LOFC wants from each position: which metric matters, its weight, and a floor.

    A constructed, documented stand-in. weight drives the Phase 4 composite score;
    min_percentile drives the Phase 7 on-profile filter.
    """

    __tablename__ = "identity_profiles"
    __table_args__ = (
        UniqueConstraint("position_group", "metric", name="uq_position_metric"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    position_group: Mapped[str] = mapped_column(String, index=True)
    metric: Mapped[str] = mapped_column(String)
    weight: Mapped[float] = mapped_column(Float)
    min_percentile: Mapped[float | None] = mapped_column(Float, nullable=True)
    notes: Mapped[str | None] = mapped_column(String, nullable=True)


class PlayerPercentile(Base):
    """A player's percentile in one metric, ranked within their position and league.

    Long format (one row per player-metric) so the dashboard can draw percentile bars.
    Only rankable players (450+ minutes) are ranked. Phase 4 output.
    """

    __tablename__ = "player_percentiles"
    __table_args__ = (
        UniqueConstraint("player_id", "competition_id", "season_id", "metric",
                         name="uq_percentile_player_competition_season_metric"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    player_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("players.player_id"), index=True)
    competition_id: Mapped[int] = mapped_column(Integer, index=True)
    season_id: Mapped[int] = mapped_column(Integer)
    position_group: Mapped[str] = mapped_column(String, index=True)
    metric: Mapped[str] = mapped_column(String, index=True)
    percentile: Mapped[float] = mapped_column(Float)


class PlayerScore(Base):
    """Per-player scores within position and league. Phase 4 output.

    performance_score: how good (broad, role-relevant stats, equal weight) - data only.
    fit_score: match to the identity profile (focused, identity-weighted) - configurable.
    Both 0-100, comparable. Ranks are within competition + position group.
    """

    __tablename__ = "player_scores"
    __table_args__ = (
        UniqueConstraint("player_id", "competition_id", "season_id",
                         name="uq_score_player_competition_season"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    player_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("players.player_id"), index=True)
    competition_id: Mapped[int] = mapped_column(Integer, index=True)
    season_id: Mapped[int] = mapped_column(Integer)
    position_group: Mapped[str] = mapped_column(String, index=True)

    performance_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    fit_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    performance_rank: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fit_rank: Mapped[int | None] = mapped_column(Integer, nullable=True)


class PlayerScorecard(Base):
    """The club's 1-5 recruitment composite per player (model/scorecard.py), persisted.

    This is the LIVE ranking model (the old player_scores Quality/Fit is retired), stored so
    the offline shortlist pipeline and the BI layer read the same numbers the dashboard shows.

    Scored WITHIN season + league + position group. One row per player-season PER ARCHETYPE:
    'All Metrics' (the default, full-profile) for everyone, plus a row per club archetype for
    the positions that have them (Full Back, Winger) so the lens is queryable in BI.

    TWO composites, deliberately kept as separate columns:
      * objective_composite -- Performance + Physical only, 100% real Impect + SkillCorner
        data. THIS is the ranking (the shortlist sorts on it).
      * full_composite -- adds the MODELLED Financial Fit + Resale Potential, which rest on the
        modelled wage grid and the valuation regression (a screening prior, NOT decision-grade).
        Anything reading this column directly must treat it as part-modelled.

    veto / below_min_composite mirror the club's "< 2.0 on a dimension" and "< 3.0 composite"
    rules. They are ADVISORY FLAGS ONLY and never exclude a player from the ranking.
    """

    __tablename__ = "player_scorecards"
    __table_args__ = (
        UniqueConstraint("player_id", "competition_id", "season_id", "archetype",
                         name="uq_scorecard_player_competition_season_archetype"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    player_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("players.player_id"), index=True)
    competition_id: Mapped[int] = mapped_column(Integer, index=True)
    season_id: Mapped[int] = mapped_column(Integer, index=True)
    position_group: Mapped[str] = mapped_column(String, index=True)
    # 'All Metrics' = the full-profile default; otherwise a club archetype (Full Back / Winger).
    archetype: Mapped[str] = mapped_column(String, index=True)

    # The 1-5 dimension bands. Financial/Resale are MODELLED and are NULL for players with no
    # market value (Scottish/PL2) -- they simply drop out and the composite renormalises.
    performance_band: Mapped[float | None] = mapped_column(Float, nullable=True)
    physical_band: Mapped[float | None] = mapped_column(Float, nullable=True)
    financial_band: Mapped[float | None] = mapped_column(Float, nullable=True)
    resale_band: Mapped[float | None] = mapped_column(Float, nullable=True)

    # Psychological/Medical are human scout inputs (scout_scores.resolve_bands), NULL until
    # both dimensions of an assessment exist for the player (Decision 9).
    psychological_band: Mapped[float | None] = mapped_column(Float, nullable=True)
    medical_band: Mapped[float | None] = mapped_column(Float, nullable=True)

    objective_composite: Mapped[float | None] = mapped_column(Float, nullable=True)
    objective_weight_covered: Mapped[float | None] = mapped_column(Float, nullable=True)
    full_composite: Mapped[float | None] = mapped_column(Float, nullable=True)
    full_weight_covered: Mapped[float | None] = mapped_column(Float, nullable=True)
    # assessed_composite: Performance + Physical + Psychological + Medical (Decision 15) --
    # deliberately excludes the modelled Financial/Resale dimensions. NULL unless both scout
    # dimensions are present (Decision 9).
    assessed_composite: Mapped[float | None] = mapped_column(Float, nullable=True)
    assessed_weight_covered: Mapped[float | None] = mapped_column(Float, nullable=True)

    veto: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    below_min_composite: Mapped[bool | None] = mapped_column(Boolean, nullable=True)

    # The pool his percentiles came from (model/scorecard.pool_assignment): 'position' (his own
    # league-season position group) or 'midfield' (a thin Defensive / Central / Attacking Mid
    # group rated against all the league-season's midfielders), and how many players it holds.
    # NULL only on rows scored before 2026-11-16; readers then count with the same rule.
    peer_pool: Mapped[str | None] = mapped_column(String, nullable=True)
    peer_pool_size: Mapped[int | None] = mapped_column(Integer, nullable=True)


class Archetype(Base):
    """A player's playing-style cluster within their position. Phase 5 output.

    cluster_id and cluster_label come from k-means on the players' style profiles
    (across all leagues). The grouping is data-driven; the label is auto-generated
    from the cluster's standout metrics. distance_to_centroid shows how typical the
    player is of their cluster (smaller = more typical).
    """

    __tablename__ = "archetypes"
    __table_args__ = (
        UniqueConstraint("player_id", "competition_id", "season_id",
                         name="uq_archetype_player_competition_season"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    player_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("players.player_id"), index=True)
    competition_id: Mapped[int] = mapped_column(Integer, index=True)
    season_id: Mapped[int] = mapped_column(Integer)
    position_group: Mapped[str] = mapped_column(String, index=True)
    cluster_id: Mapped[int] = mapped_column(Integer)
    cluster_label: Mapped[str] = mapped_column(String, index=True)
    distance_to_centroid: Mapped[float] = mapped_column(Float)


class Valuation(Base):
    """Fair value vs actual market value per player. Phase 6 output.

    market_value_eur is the real Transfermarkt 2015/16 value (the model's target).
    fair_value_eur is what the model predicts a player at this performance/age/position
    should be worth. undervaluation_eur = fair - actual (positive = a bargain). Fair
    values are out-of-fold cross-validation predictions, so no player is priced by a
    model that trained on them.
    """

    __tablename__ = "valuations"
    __table_args__ = (
        UniqueConstraint("player_id", "competition_id", "season_id",
                         name="uq_valuation_player_competition_season"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    player_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("players.player_id"), index=True)
    competition_id: Mapped[int] = mapped_column(Integer, index=True)
    season_id: Mapped[int] = mapped_column(Integer)
    position_group: Mapped[str] = mapped_column(String, index=True)

    age: Mapped[float | None] = mapped_column(Float, nullable=True)
    market_value_eur: Mapped[float] = mapped_column(Float)
    fair_value_eur: Mapped[float] = mapped_column(Float)
    undervaluation_eur: Mapped[float] = mapped_column(Float)
    undervaluation_pct: Mapped[float] = mapped_column(Float, index=True)
    model_version: Mapped[str] = mapped_column(String)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime, server_default=func.now())


class WageEstimate(Base):
    """Modelled weekly wage by league, position group, age band and performance tier.

    A constructed stand-in (source flagged), anchored per league to published wage
    reporting (Capology / SalarySport averages, club accounts). Never derived from
    market value. Replaced wholesale when real wage data arrives. Drives the Phase 7
    wage gate; the low/high band expresses estimate uncertainty so borderline players
    are flagged for human judgement rather than silently dropped.
    """

    __tablename__ = "wage_estimates"
    __table_args__ = (
        UniqueConstraint("competition_id", "position_group", "age_band", "performance_tier",
                         name="uq_wage_estimate_league_position_age_tier"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    competition_id: Mapped[int] = mapped_column(Integer, index=True)
    position_group: Mapped[str] = mapped_column(String, index=True)
    age_band: Mapped[str] = mapped_column(String)
    performance_tier: Mapped[str] = mapped_column(String)
    estimated_weekly_wage_gbp: Mapped[int] = mapped_column(Integer)
    wage_low_gbp: Mapped[int] = mapped_column(Integer)
    wage_high_gbp: Mapped[int] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String)


class Shortlist(Base):
    """The final ranked shortlist per position. Phase 7 output.

    One row per candidate, with both affordability gates (transfer fee and modelled wage)
    and the on-profile flag, ranked within position. is_near_miss marks rows shown only
    because nothing passed all gates (so the screen is never blank).
    """

    __tablename__ = "shortlists"
    __table_args__ = (
        UniqueConstraint("player_id", "competition_id", "season_id",
                         name="uq_shortlist_player_competition_season"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    player_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("players.player_id"), index=True)
    competition_id: Mapped[int] = mapped_column(Integer, index=True)
    season_id: Mapped[int] = mapped_column(Integer)
    position_group: Mapped[str] = mapped_column(String, index=True)

    rank: Mapped[int] = mapped_column(Integer)
    affordable_fee: Mapped[bool] = mapped_column(Boolean)
    affordable_wage: Mapped[bool] = mapped_column(Boolean)
    on_profile: Mapped[bool] = mapped_column(Boolean)
    is_near_miss: Mapped[bool] = mapped_column(Boolean, index=True)

    # THE RANKING KEY: the club's objective 1-5 composite (Performance + Physical, real data),
    # copied from player_scorecards. full_composite adds the MODELLED money dimensions and is
    # carried for reference only -- it never orders the shortlist.
    objective_composite: Mapped[float | None] = mapped_column(Float, nullable=True)
    full_composite: Mapped[float | None] = mapped_column(Float, nullable=True)

    performance_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    # RETIRED: the old invented Style-fit. Kept for historical comparison; ranks nothing.
    fit_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    undervaluation_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    market_value_eur: Mapped[float | None] = mapped_column(Float, nullable=True)
    estimated_weekly_wage_gbp: Mapped[int | None] = mapped_column(Integer, nullable=True)
    wage_low_gbp: Mapped[int | None] = mapped_column(Integer, nullable=True)
    wage_high_gbp: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # True when the ceiling falls inside the estimate band: affordable on the low
    # estimate, not on the high one, so worth a human judgement call.
    wage_marginal: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    wage_ceiling_gbp: Mapped[int | None] = mapped_column(Integer, nullable=True)
    transfer_budget_eur: Mapped[float] = mapped_column(Float)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime, server_default=func.now())


class WatchlistEntry(Base):
    """A player the recruiter is tracking, with a status and a free-text note.

    USER DATA: never written or cleared by the pipeline. Keyed by the same
    (player, league, season) triple as every player row, so watching a specific
    season-row is unambiguous even for mid-season movers.
    """

    __tablename__ = "watchlist"
    __table_args__ = (
        UniqueConstraint("player_id", "competition_id", "season_id",
                         name="uq_watchlist_player_competition_season"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    player_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("players.player_id"), index=True)
    competition_id: Mapped[int] = mapped_column(Integer, index=True)
    season_id: Mapped[int] = mapped_column(Integer)
    note: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(String, server_default="Watching")   # the stage
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime, server_default=func.now(),
                                                          onupdate=func.now())
    # owner 2026-11-23 (Watchlist redesign): one shared department list, one entry per player
    # (the page shows a player's latest row; older rows are kept, never merged)
    drop_reason: Mapped[str | None] = mapped_column(String, nullable=True)        # optional
    owner_user_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    next_step: Mapped[str | None] = mapped_column(String, nullable=True)
    due_date: Mapped[datetime.date | None] = mapped_column(Date, nullable=True)
    added_by_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    stage_changed_at: Mapped[datetime.datetime | None] = mapped_column(DateTime, nullable=True)
    note_updated_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    note_updated_at: Mapped[datetime.datetime | None] = mapped_column(DateTime, nullable=True)
    # a snapshot when added, for "What changed since added"
    added_rating: Mapped[float | None] = mapped_column(Float, nullable=True)
    added_club: Mapped[str | None] = mapped_column(String, nullable=True)
    added_competition_id: Mapped[int | None] = mapped_column(Integer, nullable=True)


class WatchlistDismissed(Base):
    """A "Suggested from scout reports" entry someone dismissed (owner 2026-11-23). Keyed by the
    scout report: a newer Sign / Monitor Priority report for the player is suggested again.
    USER DATA: never written or cleared by the pipeline."""

    __tablename__ = "watchlist_dismissed"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    report_id: Mapped[int] = mapped_column(Integer, unique=True, index=True)
    player_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    dismissed_at: Mapped[datetime.datetime] = mapped_column(DateTime, server_default=func.now())


class User(Base):
    """A person who can record or approve an assessment.

    USER DATA: never written or cleared by the pipeline. Passwords are stored only as a
    scrypt hash (see dashboard/auth.py); the plaintext never reaches the database.
    """

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String, unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String)
    role: Mapped[str] = mapped_column(String)          # scout | medical | head_of_recruitment | admin
    password_hash: Mapped[str] = mapped_column(String)
    is_active: Mapped[bool] = mapped_column(Boolean, server_default="true")
    # Login throttling state (dashboard/auth.py). Stored on the row rather than in process
    # memory so a lockout survives a Streamlit restart.
    failed_logins: Mapped[int] = mapped_column(Integer, server_default="0")
    locked_until: Mapped[datetime.datetime | None] = mapped_column(DateTime, nullable=True)
    # True after an admin sets a password on the user's behalf; the login page then forces a
    # change before anything else is shown, so an admin-chosen password is never a standing one.
    must_change_password: Mapped[bool] = mapped_column(Boolean, server_default="false")
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime, server_default=func.now())


class ScoutAssessment(Base):
    """One person's judgement of one dimension for one player-season.

    Decision 14: a `submitted` assessment SCORES. Sign-off does not gate visibility or
    ranking -- it marks the assessment approved and controls what may be exported as final.
    Nothing here is ever deleted, so disagreement between two assessors stays visible.

    `status` is one of `draft` / `submitted` / `signed_off` / `rejected` -- no CHECK
    constraint enforces this (application-layer rule, like the rest of this table's status
    handling). `rejected` is a fourth, terminal outcome: a Head of Recruitment (or admin)
    declined a `submitted` assessment with a mandatory `rejection_reason`. It is NOT a
    deletion -- the row and its criterion scores stay exactly as entered, attributed to their
    author -- it simply stops scoring (`model.scout_scores` only resolves `submitted` /
    `signed_off` rows) and drops out of the sign-off queue. `approved_by` / `approved_at` are
    reused to record who rejected it and when, since they already mean "the reviewer who
    acted on this row and when", not "who approved this".

    Deliberately NOT unique on (player_id, competition_id, season_id, dimension), unlike its
    player/competition/season-keyed siblings elsewhere in this file (PlayerSeasonMetric,
    PlayerScore, Archetype, ...): several people may assess the same player-season on the
    same dimension, and every one of their rows is kept so disagreement between assessors
    stays visible rather than being overwritten. See test_store.py for the regression test
    that guards against a future unique constraint being added here.
    """

    __tablename__ = "scout_assessments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    player_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("players.player_id"), index=True)
    competition_id: Mapped[int] = mapped_column(Integer, index=True)
    season_id: Mapped[int] = mapped_column(Integer, index=True)
    dimension: Mapped[str] = mapped_column(String, index=True)   # Psychological | Medical Risk
    author_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"))
    band: Mapped[float | None] = mapped_column(Float, nullable=True)
    band_note: Mapped[str | None] = mapped_column(String, nullable=True)
    screening_failed: Mapped[bool] = mapped_column(Boolean, server_default="false")
    notes: Mapped[str | None] = mapped_column(String, nullable=True)
    status: Mapped[str] = mapped_column(String, server_default="draft")
    approved_by: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    approved_at: Mapped[datetime.datetime | None] = mapped_column(DateTime, nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(String, nullable=True)

    # The player report's narrative, written by the assessor and NEVER generated (template
    # prose built from percentiles would read as filler to a chairman). All three are
    # optional: a scout assessing a player before a fixture may record bands with no prose,
    # and the report then says no narrative was recorded rather than inventing one.
    summary: Mapped[str | None] = mapped_column(String, nullable=True)
    why_sign: Mapped[str | None] = mapped_column(String, nullable=True)
    considerations: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime.datetime] = mapped_column(DateTime, server_default=func.now(),
                                                          onupdate=func.now())


class ScoutCriterionScore(Base):
    """One criterion inside an assessment. Psychological criteria carry `score` (1-5);
    medical screening criteria carry `passed`. Exactly one of the two is set -- that is an
    application-layer rule, not a database constraint: there is deliberately no CHECK
    enforcing it, because a later plan may add further kinds this schema has not
    anticipated."""

    __tablename__ = "scout_criterion_scores"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    assessment_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("scout_assessments.id", ondelete="CASCADE"), index=True)
    criterion_key: Mapped[str] = mapped_column(String)
    score: Mapped[int | None] = mapped_column(Integer, nullable=True)
    passed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)


class PlayerInjury(Base):
    """One injury spell. Scraped from Transfermarkt, or entered by hand where
    Transfermarkt has no coverage (Scottish/PL2).

    ONE SCHEMA, TWO PROVENANCES: `source` records where the row came from, and the
    availability rule deliberately never inspects it -- a hand-entered Scottish
    player and a scraped League One player are computed identically and are directly
    comparable. Only the display differs.
    """

    __tablename__ = "player_injuries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    player_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("players.player_id"),
                                           index=True)
    tm_player_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    season_label: Mapped[str] = mapped_column(String)          # "25/26"
    injury_type_raw: Mapped[str] = mapped_column(String)       # Transfermarkt's own wording
    injury_category: Mapped[str] = mapped_column(String, index=True)
    date_from: Mapped[datetime.date | None] = mapped_column(Date, nullable=True)
    date_until: Mapped[datetime.date | None] = mapped_column(Date, nullable=True)
    days_out: Mapped[int] = mapped_column(Integer, server_default="0")
    games_missed: Mapped[int] = mapped_column(Integer, server_default="0")
    source: Mapped[str] = mapped_column(String, server_default="transfermarkt")
    created_at: Mapped[datetime.datetime] = mapped_column(DateTime, server_default=func.now())
    entered_by: Mapped[int | None] = mapped_column(Integer, ForeignKey("users.id"), nullable=True)
    # The day Transfermarkt was scraped for this row (N53, owner 2026-12-07) -- not the day it
    # was loaded (`created_at`): a reload of an old file must not make old data look new.
    scraped_on: Mapped[datetime.date | None] = mapped_column(Date, nullable=True)


# The curated SkillCorner physical metrics, shared by the team and player tables.
# Per-90 rates plus peak speed; the raw per-match columns stay in the source file.
SKILLCORNER_METRICS = [
    "distance_p90", "m_per_min_p90", "running_distance_p90",
    "hsr_distance_p90", "hsr_count_p90", "sprint_distance_p90", "sprint_count_p90",
    "hi_distance_p90", "hi_count_p90", "psv99_kmh", "top5_psv99_kmh",
    "medium_accel_count_p90", "high_accel_count_p90",
    "medium_decel_count_p90", "high_decel_count_p90",
    "explosive_accel_to_hsr_p90", "explosive_accel_to_sprint_p90", "cod_count_p90",
]


class SkillCornerTeamSeason(Base):
    """Team-level physical output per season: all 24 League One clubs.

    From the club-provided SkillCorner export (tracking data). This is the only
    granularity available for non-LOFC teams, so it powers league benchmarking,
    never per-candidate physical scores.
    """

    __tablename__ = "skillcorner_team_season"
    __table_args__ = (
        UniqueConstraint("sc_team_id", "season_label", name="uq_sc_team_season"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sc_team_id: Mapped[int] = mapped_column(Integer, index=True)
    team_name: Mapped[str] = mapped_column(String, index=True)
    season_label: Mapped[str] = mapped_column(String)
    matches_measured: Mapped[int] = mapped_column(Integer)
    avg_minutes: Mapped[float | None] = mapped_column(Float, nullable=True)
    distance_p90: Mapped[float | None] = mapped_column(Float, nullable=True)
    m_per_min_p90: Mapped[float | None] = mapped_column(Float, nullable=True)
    running_distance_p90: Mapped[float | None] = mapped_column(Float, nullable=True)
    hsr_distance_p90: Mapped[float | None] = mapped_column(Float, nullable=True)
    hsr_count_p90: Mapped[float | None] = mapped_column(Float, nullable=True)
    sprint_distance_p90: Mapped[float | None] = mapped_column(Float, nullable=True)
    sprint_count_p90: Mapped[float | None] = mapped_column(Float, nullable=True)
    hi_distance_p90: Mapped[float | None] = mapped_column(Float, nullable=True)
    hi_count_p90: Mapped[float | None] = mapped_column(Float, nullable=True)
    psv99_kmh: Mapped[float | None] = mapped_column(Float, nullable=True)
    top5_psv99_kmh: Mapped[float | None] = mapped_column(Float, nullable=True)
    medium_accel_count_p90: Mapped[float | None] = mapped_column(Float, nullable=True)
    high_accel_count_p90: Mapped[float | None] = mapped_column(Float, nullable=True)
    medium_decel_count_p90: Mapped[float | None] = mapped_column(Float, nullable=True)
    high_decel_count_p90: Mapped[float | None] = mapped_column(Float, nullable=True)
    explosive_accel_to_hsr_p90: Mapped[float | None] = mapped_column(Float, nullable=True)
    explosive_accel_to_sprint_p90: Mapped[float | None] = mapped_column(Float, nullable=True)
    cod_count_p90: Mapped[float | None] = mapped_column(Float, nullable=True)


class SkillCornerPlayerSeason(Base):
    """Player-level physical output per season: LOFC's own squad only.

    Matched to our players table by birth date + name where possible, so physical
    data joins onto scores and profiles for our squad. Other clubs' players have
    no tracking data in this export.
    """

    __tablename__ = "skillcorner_player_season"
    __table_args__ = (
        UniqueConstraint("sc_player_id", "season_label", name="uq_sc_player_season"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sc_player_id: Mapped[int] = mapped_column(Integer, index=True)
    player_name: Mapped[str] = mapped_column(String, index=True)
    birth_date: Mapped[datetime.date | None] = mapped_column(Date, nullable=True)
    # Our StatsBomb player_id when the DOB+name match succeeds; null otherwise.
    player_id: Mapped[int | None] = mapped_column(BigInteger, ForeignKey("players.player_id"),
                                                  nullable=True, index=True)
    season_label: Mapped[str] = mapped_column(String)
    matches_measured: Mapped[int] = mapped_column(Integer)
    avg_minutes: Mapped[float | None] = mapped_column(Float, nullable=True)
    distance_p90: Mapped[float | None] = mapped_column(Float, nullable=True)
    m_per_min_p90: Mapped[float | None] = mapped_column(Float, nullable=True)
    running_distance_p90: Mapped[float | None] = mapped_column(Float, nullable=True)
    hsr_distance_p90: Mapped[float | None] = mapped_column(Float, nullable=True)
    hsr_count_p90: Mapped[float | None] = mapped_column(Float, nullable=True)
    sprint_distance_p90: Mapped[float | None] = mapped_column(Float, nullable=True)
    sprint_count_p90: Mapped[float | None] = mapped_column(Float, nullable=True)
    hi_distance_p90: Mapped[float | None] = mapped_column(Float, nullable=True)
    hi_count_p90: Mapped[float | None] = mapped_column(Float, nullable=True)
    psv99_kmh: Mapped[float | None] = mapped_column(Float, nullable=True)
    top5_psv99_kmh: Mapped[float | None] = mapped_column(Float, nullable=True)
    medium_accel_count_p90: Mapped[float | None] = mapped_column(Float, nullable=True)
    high_accel_count_p90: Mapped[float | None] = mapped_column(Float, nullable=True)
    medium_decel_count_p90: Mapped[float | None] = mapped_column(Float, nullable=True)
    high_decel_count_p90: Mapped[float | None] = mapped_column(Float, nullable=True)
    explosive_accel_to_hsr_p90: Mapped[float | None] = mapped_column(Float, nullable=True)
    explosive_accel_to_sprint_p90: Mapped[float | None] = mapped_column(Float, nullable=True)
    cod_count_p90: Mapped[float | None] = mapped_column(Float, nullable=True)


# ---------------------------------------------------------------------------
# Phase 11: the combined provider-neutral metric table.
# One row per player x league x season carrying ALL registry metrics, each filled
# from its single designated source (Impect / StatsBomb advanced / StatsBomb
# computed / SkillCorner). Columns are GENERATED from the metric registry so the
# schema can never drift from the definitions: adding a metric to the registry
# and autogenerating a migration is the whole change. The live tables above stay
# untouched; scoring is re-pointed at this table in a later, explicit step.
# ---------------------------------------------------------------------------
from lofc.model.metric_registry import REGISTRY as _METRIC_REGISTRY  # noqa: E402


class PlayerMetricNeutral(Base):
    """Combined 87-metric row per player-league-season (Phase 11 neutral layer)."""

    __tablename__ = "player_metrics_neutral"
    __table_args__ = (
        UniqueConstraint("player_id", "competition_id", "season_id",
                         name="uq_neutral_player_comp_season"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    player_id: Mapped[int] = mapped_column(BigInteger, index=True)
    competition_id: Mapped[int] = mapped_column(Integer, index=True)
    season_id: Mapped[int] = mapped_column(Integer, index=True)
    player_name: Mapped[str] = mapped_column(String)
    team_name: Mapped[str] = mapped_column(String)
    position_group: Mapped[str] = mapped_column(String)
    minutes: Mapped[float] = mapped_column(Float)
    rankable: Mapped[bool] = mapped_column(Boolean)


# Attach one nullable Float column per registry metric (nullable because a source
# can be absent for a season, e.g. no physical data before 2025/26).
for _spec in _METRIC_REGISTRY:
    setattr(PlayerMetricNeutral, _spec.name, mapped_column(Float, nullable=True))
del _spec


class SkillCornerMatchCount(Base):
    """How many matches SkillCorner tracked for a player in a league season (`count_match` in
    the platform's season files), written by `model.build_neutral` beside the physical metrics
    it matches. DISPLAY ONLY: kept out of `player_metrics_neutral`, whose every non-key column
    is ranked as a metric (`scorecard.metric_percentiles`)."""

    __tablename__ = "skillcorner_match_counts"
    __table_args__ = (
        UniqueConstraint("player_id", "competition_id", "season_id",
                         name="uq_sc_matches_player_comp_season"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    player_id: Mapped[int] = mapped_column(BigInteger, index=True)
    competition_id: Mapped[int] = mapped_column(Integer)
    season_id: Mapped[int] = mapped_column(Integer)
    matches: Mapped[int] = mapped_column(Integer)


class TransfermarktSquad(Base):
    """The REGISTERED squad at every club we cover, as scraped from Transfermarkt.

    WHY THIS TABLE EXISTS. Impect knows a player only once he has PLAYED, so it cannot
    answer "who is at this club" -- five matches into 2026/27 that question returned 16 of
    Leyton Orient's 33 players. Transfermarkt publishes the registered squad, which is what
    the question actually means, and is the only source for contract expiry and height.

    The scrape has always landed in `data/reference/transfermarkt/efl_values.csv`, and the
    pipeline stages that consume it (valuation, identity, player_bio, the injury scraper)
    read that file directly -- correctly, since they run alongside the scraper. The
    DASHBOARD also read it, which made the Squads & loans page depend on the app process
    sharing a filesystem with the scrape. This table removes that: the scrape loads here,
    and the dashboard reads here, exactly as the injury scrape already does via
    `player_injuries`.

    A SNAPSHOT, NOT A HISTORY. Rows are replaced wholesale on each load. That is the
    opposite of `player_injuries`, deliberately: an injury spell the scraper did not revisit
    is still true, whereas a squad row for a player who has left is simply wrong. The volume
    guard in `store/squads.py` is what stops a truncated scrape emptying the table -- the
    11 Aug 2026 incident, where a degraded scrape reported success and destroyed 1,381
    contract dates, is why that guard exists.
    """

    __tablename__ = "transfermarkt_squads"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tm_player_id: Mapped[int] = mapped_column(BigInteger, index=True)
    league_code: Mapped[str | None] = mapped_column(String, nullable=True)
    competition_id: Mapped[int] = mapped_column(Integer, index=True)
    club_name: Mapped[str] = mapped_column(String, index=True)
    player_name: Mapped[str] = mapped_column(String)
    date_of_birth: Mapped[datetime.date | None] = mapped_column(Date, nullable=True)
    position: Mapped[str | None] = mapped_column(String, nullable=True)
    height_cm: Mapped[float | None] = mapped_column(Float, nullable=True)
    foot: Mapped[str | None] = mapped_column(String, nullable=True)
    contract_until: Mapped[datetime.date | None] = mapped_column(Date, nullable=True)
    market_value_eur: Mapped[float | None] = mapped_column(Float, nullable=True)
    # When this snapshot was taken. The UI shows the age of the contract data from
    # MAX(scraped_at); it used to read the CSV file's mtime, which any `touch` would move.
    scraped_at: Mapped[datetime.datetime] = mapped_column(DateTime, server_default=func.now())


class ScoutReport(Base):
    """One match report written by a club scout, read from the scouting sheet.

    PROVENANCE. Scouts file these through a JotForm form; JotForm writes each submission
    into a Google Sheet; the platform READS that sheet and never writes to it (the
    service-account token carries only `spreadsheets.readonly`, and a write attempt was
    confirmed to return HTTP 403 on 2026-09-28). The sheet is the source of truth for now
    -- if the form is ever rebuilt inside the platform, the direction reverses and this
    table becomes the origin. Both must never be writable at once: a spreadsheet has no
    concept of who owns a row, so two writers means two truths and no referee.

    THE KEY IS JOTFORM'S. `submission_id` is unique across all 437 live rows and STABLE
    ACROSS EDITS, which is what lets an edited report upsert rather than duplicate. Our
    own autoincrement id exists only because the rest of the schema uses one.

    NOT EVERY REPORT LINKS TO A PLAYER, AND THAT IS CORRECT. `player_id` is nullable.
    Matching is on name + date of birth -- the rule `model/identity.py` already trusts --
    and links 200 of the 350 scouted players with ZERO ambiguous matches. The other 152
    are non-league and academy players outside the seven leagues the platform holds data
    for; they are exactly who a scout is sent to watch. Their reports are stored and shown
    in full, without a rating. A `player_id` is never minted for them: twelve tables carry
    a foreign key to `players`, and a row with no metrics would reach the ranking, the peer
    pools and the scorecards.

    `linkable` is False for the form's "A New Player" dropdown option, chosen 19 times --
    the most frequent "player" in the sheet. Nineteen unrelated reports about nineteen
    different people, which must never be joined into one identity.

    ROWS ARE NEVER DELETED. A report that was filed is a fact. If one disappears from the
    sheet, `missing_since` is stamped and the row stays -- the same principle as the
    injury loader, and the opposite of the squad snapshot.
    """

    __tablename__ = "scout_reports"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    submission_id: Mapped[str] = mapped_column(String, unique=True, index=True)

    scout: Mapped[str | None] = mapped_column(String, index=True, nullable=True)
    observation: Mapped[str | None] = mapped_column(String, nullable=True)   # Live / Video
    report_type: Mapped[str | None] = mapped_column(String, nullable=True)

    player_name: Mapped[str | None] = mapped_column(String, index=True, nullable=True)
    club_name: Mapped[str | None] = mapped_column(String, index=True, nullable=True)
    foot: Mapped[str | None] = mapped_column(String, nullable=True)

    home_team: Mapped[str | None] = mapped_column(String, nullable=True)
    away_team: Mapped[str | None] = mapped_column(String, nullable=True)
    # DD-MM-YYYY in the sheet. Parsed with an explicit format: a default pandas read is
    # month-first and would silently mis-date 143 of the 437 live reports (33%) --
    # Joe Lewis's 10 February report would read as 2 October.
    fixture_date: Mapped[datetime.date | None] = mapped_column(Date, index=True, nullable=True)

    comments: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The scout's own vocabulary, kept verbatim -- 35 codes, none of which are the
    # platform's eight position groups. RCB means the right-sided centre back of a back
    # three; mapping it to "Centre Back" would assert something the scout did not say.
    # JSON rather than a Postgres ARRAY so the same model runs on the sqlite used in tests.
    positions_played: Mapped[list | None] = mapped_column(JSON, nullable=True)
    recommended_positions: Mapped[list | None] = mapped_column(JSON, nullable=True)

    grade: Mapped[str | None] = mapped_column(String, index=True, nullable=True)
    squad_role: Mapped[str | None] = mapped_column(String, nullable=True)
    verdict: Mapped[str | None] = mapped_column(String, index=True, nullable=True)
    edit_url: Mapped[str | None] = mapped_column(String, nullable=True)

    # Sparse in the sheet -- Submission Date is blank on 22 of 437 rows, Last Update on
    # 310. Absent stays absent: never now(), never the epoch.
    submitted_at: Mapped[datetime.date | None] = mapped_column(Date, nullable=True)
    updated_at: Mapped[datetime.date | None] = mapped_column(Date, nullable=True)

    linkable: Mapped[bool] = mapped_column(Boolean, default=True)
    # True when `player_name` was read out of the report text because the scout selected
    # the form's "A New Player" option. The interface marks these, because a name recovered
    # from free text is evidence of who was watched, not a confirmed identity. Such a row is
    # never linkable, whatever name was recovered.
    name_from_report: Mapped[bool] = mapped_column(Boolean, default=False)
    player_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("players.player_id"), index=True, nullable=True)

    first_seen_at: Mapped[datetime.datetime] = mapped_column(DateTime, server_default=func.now())
    last_synced_at: Mapped[datetime.datetime] = mapped_column(DateTime, server_default=func.now())
    # Stamped when a report we have seen is no longer in the sheet. The row stays.
    missing_since: Mapped[datetime.datetime | None] = mapped_column(DateTime, nullable=True)


class ScoutPlayerLookup(Base):
    """The `Player Names` tab -- the controlled list behind the form's Player dropdown.

    THIS TABLE IS WHY IDENTITY MATCHING IS SAFE. The reports themselves carry only a
    player's NAME, and name-only matching against `players` links 279 of 350 but leaves
    13 names claimed by two different people -- thirteen chances to attach one man's
    scout report to another. This tab carries DATE OF BIRTH, and name + date of birth
    links 200 with ZERO ambiguity. Fewer matches, no landmines; the platform already
    made the same trade in `model/identity.py` after the 54-namesake audit.

    A snapshot of a lookup list, so rows are replaced wholesale -- unlike the reports,
    a name removed from the dropdown is simply no longer offered.
    """

    __tablename__ = "scout_player_lookup"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    player_name: Mapped[str] = mapped_column(String, index=True)
    # 2,903 of 4,598 rows carry a parseable one. The column also holds values like
    # "19 yrs" for players whose birthday nobody recorded, which parse to NULL.
    date_of_birth: Mapped[datetime.date | None] = mapped_column(Date, index=True, nullable=True)
    # The sheet's own id, formatted "Aaron Bouwman (39322)". A sortitoutsi reference,
    # not a Transfermarkt or Impect one, so it cannot join to anything we hold -- kept
    # because it is the club's handle for the player and may become joinable later.
    source_ref: Mapped[str | None] = mapped_column(String, nullable=True)
    profile_url: Mapped[str | None] = mapped_column(String, nullable=True)
    flagged: Mapped[str | None] = mapped_column(String, nullable=True)
    scraped_at: Mapped[datetime.datetime] = mapped_column(DateTime, server_default=func.now())


class ScoutSync(Base):
    """One row per completed sync of the scouting sheet: what was read, and when.

    TWO JOBS. It is the change detector -- `digest` is a hash of the whole pull, and a
    run whose digest matches the last one stops before opening a database transaction,
    which is the overwhelmingly common case at a 60-second poll against a sheet that
    changes a few times a day.

    It is also the freshness record the DASHBOARD reads. Register P14 exists because
    `player_metrics_neutral` and `player_scorecards` carry no timestamp at all, so a
    failed Monday cron serves last week's numbers looking completely normal. This table
    is the first piece of scoring-adjacent data that can say how old it is, and the
    dashboard cache is keyed on `digest` so the page refreshes the moment the data
    actually changes rather than on a timer.
    """

    __tablename__ = "scout_sync"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    digest: Mapped[str] = mapped_column(String, index=True)
    synced_at: Mapped[datetime.datetime] = mapped_column(DateTime, server_default=func.now())
    reports_seen: Mapped[int] = mapped_column(Integer, default=0)
    reports_written: Mapped[int] = mapped_column(Integer, default=0)
    # False when the pull was identical to the previous one and nothing was written.
    changed: Mapped[bool] = mapped_column(Boolean, default=True)


class PlayerDetailMetric(Base):
    """Display-only detail per player-season, stored long (one row per metric) so a new
    family needs no migration: Impect zones / lanes / receptions by availability, Impect's
    own scores, SkillCorner in- and out-of-possession physical. Never read by scoring.

    `value_p90` is per 90 for counts and physical volumes, the minutes-weighted rating for
    an Impect score, and metres per minute as given. `total` is the season total where one
    exists (Impect counts), else NULL."""
    __tablename__ = "player_detail_metrics"
    __table_args__ = (
        UniqueConstraint("player_id", "competition_id", "season_id", "metric",
                         name="uq_detail_player_comp_season_metric"),
        Index("ix_detail_pool_metric", "competition_id", "season_id", "metric"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    player_id: Mapped[int] = mapped_column(BigInteger, index=True)
    competition_id: Mapped[int] = mapped_column(Integer)
    season_id: Mapped[int] = mapped_column(Integer)
    metric: Mapped[str] = mapped_column(String)
    value_p90: Mapped[float] = mapped_column(Float)
    total: Mapped[float | None] = mapped_column(Float, nullable=True)


class PlayerStyleSignal(Base):
    """Raw playing-style signals per player-season (`model/styles.py`), stored long so a new
    signal needs no migration. Percentiles are taken at read time, within league + season +
    position over 450+ minute players. Labels only -- NEVER read by scoring."""
    __tablename__ = "player_style_signals"
    __table_args__ = (
        UniqueConstraint("player_id", "competition_id", "season_id", "signal",
                         name="uq_style_player_comp_season_signal"),
        Index("ix_style_pool", "competition_id", "season_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    player_id: Mapped[int] = mapped_column(BigInteger)
    competition_id: Mapped[int] = mapped_column(Integer)
    season_id: Mapped[int] = mapped_column(Integer)
    signal: Mapped[str] = mapped_column(String)
    value: Mapped[float] = mapped_column(Float)


class PlayerCurrentClub(Base):
    """Each player's club NOW, from Impect's `currentSquadId` (`model/current_club.py`).
    The club on a stats row is the club of that league-season; this is where he is today.
    `club_name` is empty where Impect names the club in no season we can see. Display only."""
    __tablename__ = "player_current_club"

    player_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=False)
    impect_squad_id: Mapped[int] = mapped_column(Integer)
    club_name: Mapped[str | None] = mapped_column(String, nullable=True)
    updated_at: Mapped[datetime.datetime | None] = mapped_column(DateTime, nullable=True)


class ImpectSquadMinutes(Base):
    """Minutes per CLUB, per player, per league-season, from the landed Impect averages files
    (`model/squad_minutes.py`). `player_metrics_neutral` names one club per league-season (the
    one he played most for); a January mover has a row here for each club. Display only."""
    __tablename__ = "impect_squad_minutes"
    __table_args__ = (
        UniqueConstraint("player_id", "impect_squad_id", "competition_id", "season_id",
                         name="uq_impect_squad_minutes"),
        Index("ix_impect_squad_minutes_league", "competition_id", "season_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    player_id: Mapped[int] = mapped_column(BigInteger, index=True)
    impect_squad_id: Mapped[int] = mapped_column(Integer)
    team_name: Mapped[str | None] = mapped_column(String, nullable=True)
    competition_id: Mapped[int] = mapped_column(Integer)
    season_id: Mapped[int] = mapped_column(Integer)
    minutes: Mapped[float] = mapped_column(Float)
    position_group: Mapped[str | None] = mapped_column(String, nullable=True)
    updated_at: Mapped[datetime.datetime | None] = mapped_column(DateTime, nullable=True)


class PipelineRun(Base):
    """One row per pipeline step, and per league inside a league-by-league step.

    Written by `store/runs.py`. A league that fails is recorded here and the other leagues
    carry on; the step and the run then finish as "partial". This is what tells a person
    WHICH league failed and when each league last refreshed (register P14)."""
    __tablename__ = "pipeline_runs"
    __table_args__ = (
        Index("ix_pipeline_runs_run_id", "run_id"),
        Index("ix_pipeline_runs_league", "competition_id", "season_id", "step"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String)
    step: Mapped[str] = mapped_column(String)
    league: Mapped[str | None] = mapped_column(String, nullable=True)
    competition_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    season_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String)          # success | failed | partial
    started_at: Mapped[datetime.datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime.datetime | None] = mapped_column(DateTime, nullable=True)
    rows: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class ImpectDefinition(Base):
    """Impect's official KPI definitions (its glossary), for the dashboard's glossary.

    In Postgres because the production dashboard reads ONLY Postgres: data/ is excluded from
    the image and not mounted, so a CSV under data/reference was invisible there. Licensed
    Impect text -- displayed in our own tool, never republished. `context_*` carries Impect's
    zone / reception-type definition where the KPI is split by one (e.g. IBWL)."""
    __tablename__ = "impect_definitions"

    column: Mapped[str] = mapped_column(String, primary_key=True)
    label: Mapped[str | None] = mapped_column(String, nullable=True)
    official_definition: Mapped[str | None] = mapped_column(Text, nullable=True)
    meaning: Mapped[str | None] = mapped_column(Text, nullable=True)
    parent_kpi: Mapped[str | None] = mapped_column(String, nullable=True)
    inverted: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    context_name: Mapped[str | None] = mapped_column(String, nullable=True)
    context_label: Mapped[str | None] = mapped_column(String, nullable=True)
    context_definition: Mapped[str | None] = mapped_column(Text, nullable=True)



class ImpectMatch(Base):
    """One Impect fixture (played or not) in a league season (owner 2026-11-23, phase 4).
    Filled by `lofc.ingest.impect_matches`. Display / monitoring only."""

    __tablename__ = "impect_matches"

    match_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    iteration_id: Mapped[int] = mapped_column(Integer)
    competition_id: Mapped[int] = mapped_column(Integer, index=True)
    season_id: Mapped[int] = mapped_column(Integer)
    scheduled_at: Mapped[datetime.datetime | None] = mapped_column(DateTime, nullable=True)
    home_squad_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    away_squad_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    home_name: Mapped[str | None] = mapped_column(String, nullable=True)
    away_name: Mapped[str | None] = mapped_column(String, nullable=True)
    home_goals: Mapped[int | None] = mapped_column(Integer, nullable=True)
    away_goals: Mapped[int | None] = mapped_column(Integer, nullable=True)
    available: Mapped[bool] = mapped_column(Boolean, server_default="false")
    last_calculated_at: Mapped[datetime.datetime | None] = mapped_column(DateTime, nullable=True)
    scores_pulled_at: Mapped[datetime.datetime | None] = mapped_column(DateTime, nullable=True)
    kpis_pulled_at: Mapped[datetime.datetime | None] = mapped_column(DateTime, nullable=True)


class PlayerMatchScore(Base):
    """A player's IMPECT, Offensive and Defensive IMPECT in one match -- raw match totals (owner
    2026-11-23: Impect's default view) -- and each game's percentile within league + season +
    position over games of 20+ minutes. MONITORING ONLY: never read by scoring (P11)."""

    __tablename__ = "player_match_scores"
    __table_args__ = (UniqueConstraint("match_id", "impect_player_id", name="uq_player_match_scores"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    match_id: Mapped[int] = mapped_column(Integer)
    impect_player_id: Mapped[int] = mapped_column(Integer)
    player_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    competition_id: Mapped[int] = mapped_column(Integer)
    season_id: Mapped[int] = mapped_column(Integer)
    squad_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    position_group: Mapped[str | None] = mapped_column(String, nullable=True)
    minutes: Mapped[float | None] = mapped_column(Float, nullable=True)
    impect: Mapped[float | None] = mapped_column(Float, nullable=True)
    offensive: Mapped[float | None] = mapped_column(Float, nullable=True)
    defensive: Mapped[float | None] = mapped_column(Float, nullable=True)
    impect_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    offensive_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    defensive_pct: Mapped[float | None] = mapped_column(Float, nullable=True)


class PlayerMatchClub(Base):
    """The club's own per-game Performance / Physical / Overall (owner 2026-11-23, N21;
    `lofc.model.game_scoring`). perf / phys: {metric: {"v": value scored, "n": game total,
    "d": denominator}}; metric_pcts: {metric: percentile in the pool of 20+ minute games at
    the position}. DISPLAY ONLY -- nothing in scoring reads it (P11)."""

    __tablename__ = "player_match_club"
    __table_args__ = (UniqueConstraint("match_id", "impect_player_id", name="uq_player_match_club"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    match_id: Mapped[int] = mapped_column(Integer)
    impect_player_id: Mapped[int] = mapped_column(Integer)
    player_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True, index=True)
    competition_id: Mapped[int] = mapped_column(Integer)
    season_id: Mapped[int] = mapped_column(Integer)
    position_group: Mapped[str | None] = mapped_column(String, nullable=True)
    minutes: Mapped[float | None] = mapped_column(Float, nullable=True)
    phys_minutes: Mapped[float | None] = mapped_column(Float, nullable=True)
    perf: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    phys: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    metric_pcts: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    performance: Mapped[float | None] = mapped_column(Float, nullable=True)
    physical: Mapped[float | None] = mapped_column(Float, nullable=True)
    overall: Mapped[float | None] = mapped_column(Float, nullable=True)
    performance_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    physical_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    overall_pct: Mapped[float | None] = mapped_column(Float, nullable=True)


class FixtureAssignment(Base):
    """Which scout goes to which game (owner 2026-11-27, phase 5). fixture_key: "m:<Impect
    match id>" or "x:<manual_fixtures id>". USER DATA: never written by the pipeline."""

    __tablename__ = "fixture_assignments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    fixture_key: Mapped[str] = mapped_column(String, unique=True)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)        # a platform user, or
    scout_name: Mapped[str | None] = mapped_column(String, nullable=True)     # a typed name (no account)
    assigned_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    assigned_at: Mapped[datetime.datetime] = mapped_column(DateTime, server_default=func.now())
    how: Mapped[str | None] = mapped_column(String, nullable=True)            # "Live" / "Video" (N47)


class ManualFixture(Base):
    """A game added by hand (EFL Trophy, FA Cup, friendlies: not in our Impect licence).
    A club we hold has its squad id, so its players are listed. USER DATA."""

    __tablename__ = "manual_fixtures"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scheduled_at: Mapped[datetime.datetime] = mapped_column(DateTime, index=True)
    competition: Mapped[str | None] = mapped_column(String, nullable=True)
    home_name: Mapped[str] = mapped_column(String)
    away_name: Mapped[str] = mapped_column(String)
    home_squad_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    away_squad_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    added_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    added_at: Mapped[datetime.datetime] = mapped_column(DateTime, server_default=func.now())


class ScoutReportLink(Base):
    """A person confirmed which of our players a scout report is about (owner 2026-11-27, G2).
    The automatic linking stage (`model.scout_report_link.relink`) keeps these over its own
    result. USER DATA."""

    __tablename__ = "scout_report_links"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    submission_id: Mapped[str] = mapped_column(String, unique=True)
    player_id: Mapped[int] = mapped_column(BigInteger)
    linked_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    linked_at: Mapped[datetime.datetime] = mapped_column(DateTime, server_default=func.now())


class FixtureWatch(Base):
    """A player the scout is to watch at an assigned game (owner 2026-11-30, N33). USER DATA."""

    __tablename__ = "fixture_watch"
    __table_args__ = (UniqueConstraint("fixture_key", "player_id", name="uq_fixture_watch"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    fixture_key: Mapped[str] = mapped_column(String, index=True)
    player_id: Mapped[int] = mapped_column(BigInteger)
    added_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    added_at: Mapped[datetime.datetime] = mapped_column(DateTime, server_default=func.now())
