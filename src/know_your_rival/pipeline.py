"""End-to-end comparison: read inputs, derive metrics, compare, validate, and render a report.

Every input is optional except the scope (store, peer, marketplace, currency, period).
Problems never stop the run silently: they appear in the report's data-quality section,
and the result is marked not ok when any error was found.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from know_your_rival.adapters.amazon_child_items import read_child_items
from know_your_rival.adapters.matches_csv import read_matches
from know_your_rival.adapters.observations_csv import read_observations
from know_your_rival.adapters.shopify_orders import read_orders, summarize_orders
from know_your_rival.comparison import ComparisonRow, compare
from know_your_rival.content import (
    ContentCoding,
    cadence,
    owner_coding,
    owners_in,
    read_content,
    read_content_codebook,
    read_content_codings,
)
from know_your_rival.content_report import render_content
from know_your_rival.matching import MatchStatus, ProductMatch, compare_confirmed_listings, confirmed
from know_your_rival.metrics import derive_store_metrics
from know_your_rival.model import EntityType, Issue, Observation
from know_your_rival.ops import PolicyValue, read_ads, read_policies, read_stock, stock_series
from know_your_rival.ops_report import render_ads, render_ops
from know_your_rival.pricing import Promo, build_series, pair_pricing, read_price_snapshots, read_promos
from know_your_rival.pricing_report import render_pricing
from know_your_rival.products import OWN, Product, read_catalog, suggest_matches
from know_your_rival.products_report import render_specs
from know_your_rival.report import render_report
from know_your_rival.validation import validate
from know_your_rival.voc import (
    OWN as VOC_OWN,
)
from know_your_rival.voc import (
    Coding,
    owner_voice,
    rating_summary,
    read_codebook,
    read_codings,
    read_reviews,
)
from know_your_rival.voc_report import render_voc
from know_your_rival.workflow import compare_tasks, read_runs, read_steps, read_tasks, summarize_runs
from know_your_rival.workflow_report import render_workflows


@dataclass(frozen=True, slots=True)
class ComparisonConfig:
    store_id: str
    peer_label: str
    marketplace: str
    currency: str
    period_start: date
    period_end: date
    shopify_orders: Path | None = None
    amazon_child_items: Path | None = None
    peer_observations: Path | None = None
    matches: Path | None = None
    catalog: Path | None = None
    prices: Path | None = None
    promos: Path | None = None
    reviews: Path | None = None
    codebook: Path | None = None
    codings: Path | None = None
    workflow_tasks: Path | None = None
    run_log: Path | None = None
    workflow_steps: Path | None = None
    content: Path | None = None
    content_codebook: Path | None = None
    content_codings: Path | None = None
    ads: Path | None = None
    ads_codebook: Path | None = None
    ads_codings: Path | None = None
    policies: Path | None = None
    stock: Path | None = None


@dataclass(frozen=True, slots=True)
class ComparisonResult:
    report: str
    issues: tuple[Issue, ...]
    store_rows: tuple[ComparisonRow, ...]
    ok: bool
    sources: list[str] = field(default_factory=list)


def run_comparison(config: ComparisonConfig) -> ComparisonResult:
    issues: list[Issue] = []
    sources: list[str] = []
    own_store: list[Observation] = []
    own_listings: list[Observation] = []
    peer_store: list[Observation] = []
    peer_listings: list[Observation] = []
    all_observations: list[Observation] = []

    if config.shopify_orders is not None:
        orders = read_orders(config.shopify_orders)
        issues += list(orders.issues)
        summary = summarize_orders(
            orders,
            entity_id=config.store_id,
            marketplace=config.marketplace,
            period_start=config.period_start,
            period_end=config.period_end,
            source_file=config.shopify_orders.name,
        )
        issues += list(summary.issues)
        own_store += list(summary.observations)
        own_store += derive_store_metrics(summary.observations)
        sources.append(f"Shopify orders: {config.shopify_orders.name}")

    if config.amazon_child_items is not None:
        child = read_child_items(
            config.amazon_child_items,
            marketplace=config.marketplace,
            currency=config.currency,
            period_start=config.period_start,
            period_end=config.period_end,
        )
        issues += list(child.issues)
        own_listings += list(child.observations)
        sources.append(f"Amazon child-item report: {config.amazon_child_items.name} (headers unverified)")

    if config.peer_observations is not None:
        peer = read_observations(config.peer_observations)
        issues += list(peer.issues)
        peer_store_rows = [o for o in peer.observations if o.entity_type is EntityType.COMPETITOR_STORE]
        peer_listing_rows = [o for o in peer.observations if o.entity_type is EntityType.LISTING]
        misplaced = [o for o in peer.observations if o.entity_type is EntityType.OWN_STORE]
        for obs in misplaced:
            issues.append(
                Issue(
                    "error",
                    "own_store_in_peer_file",
                    "own-store rows belong in the Shopify orders input, not the peer file; row ignored",
                    obs.source.source_file,
                    obs.source.source_rows[0],
                )
            )
        peer_ids = {o.entity_id for o in peer_store_rows}
        if len(peer_ids) > 1:
            issues.append(
                Issue(
                    "error",
                    "multiple_peer_stores",
                    f"the peer file describes {len(peer_ids)} competitor stores; split it into one file per peer. "
                    "Store-level rows are not compared.",
                    config.peer_observations.name,
                )
            )
        else:
            peer_store = peer_store_rows
        peer_listings = peer_listing_rows
        sources.append(f"Peer figures: {config.peer_observations.name}")

    matches: tuple[ProductMatch, ...] = ()
    if config.matches is not None:
        read = read_matches(config.matches)
        issues += list(read.issues)
        matches = read.matches
        sources.append(f"Product matches: {config.matches.name}")

    spec_section = ""
    if config.catalog is not None:
        catalog = read_catalog(config.catalog)
        issues += list(catalog.issues)
        sources.append(f"Product catalog: {config.catalog.name}")
        own_products: list[Product] = [p for p in catalog.products if p.owner == OWN]
        peer_products: list[Product] = [p for p in catalog.products if p.owner != OWN]
        spec_pairs: list[tuple[Product, Product]] = []
        confirmed_pairs = {(m.own_listing_id, m.peer_listing_id) for m in confirmed(matches)}
        for match in confirmed(matches):
            own_hits = [p for p in own_products if p.product_id == match.own_listing_id]
            peer_hits = [p for p in peer_products if p.product_id == match.peer_listing_id]
            if len(peer_hits) > 1:
                issues.append(
                    Issue(
                        "error",
                        "ambiguous_product",
                        f"product {match.peer_listing_id} appears under more than one competitor; pair skipped",
                        config.catalog.name,
                    )
                )
                continue
            if own_hits and peer_hits:
                spec_pairs.append((own_hits[0], peer_hits[0]))
        spec_section = render_specs(
            own_label=config.store_id,
            pairs=spec_pairs,
            suggestions=[
                s
                for s in suggest_matches(own_products, peer_products)
                if (s.own.product_id, s.peer.product_id) not in confirmed_pairs
            ],
            own_products=own_products,
            peer_products=peer_products,
        )

    pricing_section = ""
    if config.prices is not None:
        price_read = read_price_snapshots(config.prices)
        issues += list(price_read.issues)
        promo_list: tuple[Promo, ...] = ()
        if config.promos is not None:
            promo_read = read_promos(config.promos)
            issues += list(promo_read.issues)
            promo_list = promo_read.promos
            sources.append(f"Promotions: {config.promos.name}")
        price_series = build_series(price_read.snapshots, promo_list, issues)
        pricing_section = render_pricing(
            series=price_series,
            pairs=pair_pricing(price_series, matches),
            promo_count=len(promo_list),
        )
        sources.append(f"Price snapshots: {config.prices.name}")

    voc_section = ""
    if config.reviews is not None:
        review_rows, review_issues = read_reviews(config.reviews)
        issues += list(review_issues)
        sources.append(f"Reviews: {config.reviews.name} (reviewer identities not read)")
        codebook_obj = None
        codings: list[Coding] = []
        if config.codebook is not None:
            codebook_obj, codebook_issues = read_codebook(config.codebook)
            issues += list(codebook_issues)
            sources.append(f"Codebook: {config.codebook.name} (version {codebook_obj.version})")
        if config.codings is not None and codebook_obj is not None:
            coding_rows, coding_issues = read_codings(config.codings, review_rows, codebook_obj)
            issues += list(coding_issues)
            codings = list(coding_rows)
            sources.append(f"Theme codings: {config.codings.name}")
        owners = sorted({r.owner for r in review_rows}, key=lambda o: (o != VOC_OWN, o))
        voc_ratings = [rating_summary(review_rows, owner) for owner in owners]
        voc_voices = (
            [owner_voice(review_rows, codings, codebook_obj, owner) for owner in owners] if codebook_obj else []
        )
        voc_section = render_voc(
            own_label=config.store_id,
            reviews=review_rows,
            ratings=voc_ratings,
            voices=voc_voices,
            codebook=codebook_obj,
        )

    workflow_section = ""
    if config.run_log is not None and config.workflow_steps is not None and config.workflow_tasks is not None:
        task_map, task_issues = read_tasks(config.workflow_tasks)
        issues += list(task_issues)
        run_map, run_issues = read_runs(config.run_log)
        issues += list(run_issues)
        step_rows, step_issues = read_steps(config.workflow_steps, run_map, task_map)
        issues += list(step_issues)
        run_summaries = summarize_runs(run_map, step_rows, issues)
        workflow_section = render_workflows(
            own_label=config.store_id,
            tasks=task_map,
            summaries=run_summaries,
            comparisons=compare_tasks(run_summaries),
            steps=step_rows,
        )
        sources.append(f"Workflow runs: {config.run_log.name}; steps: {config.workflow_steps.name}")

    content_section = ""
    if config.content is not None:
        content_items, content_issues = read_content(config.content)
        issues += list(content_issues)
        sources.append(f"Content items: {config.content.name} (no author fields read)")
        content_codebook = None
        content_codings_list: list[ContentCoding] = []
        if config.content_codebook is not None:
            content_codebook, cb_issues = read_content_codebook(config.content_codebook)
            issues += list(cb_issues)
            sources.append(f"Content codebook: {config.content_codebook.name} (version {content_codebook.version})")
        if config.content_codings is not None and content_codebook is not None:
            content_coding_rows, content_coding_issues = read_content_codings(
                config.content_codings, content_items, content_codebook
            )
            issues += list(content_coding_issues)
            content_codings_list = list(content_coding_rows)
            sources.append(f"Content codings: {config.content_codings.name}")
        owners_c = owners_in(content_items)
        content_section = render_content(
            own_label=config.store_id,
            items=content_items,
            cadences=[cadence(content_items, o) for o in owners_c],
            codings=(
                [owner_coding(content_items, content_codings_list, content_codebook, o) for o in owners_c]
                if content_codebook is not None
                else []
            ),
            codebook=content_codebook,
        )

    ops_sections: list[str] = []
    if config.ads is not None:
        ad_items, ad_issues = read_ads(config.ads)
        issues += list(ad_issues)
        sources.append(f"Ads (manual import): {config.ads.name}")
        ads_codebook = None
        ads_codings_list: list[ContentCoding] = []
        if config.ads_codebook is not None:
            ads_codebook, ad_cb_issues = read_content_codebook(config.ads_codebook)
            issues += list(ad_cb_issues)
            sources.append(f"Ad codebook: {config.ads_codebook.name} (version {ads_codebook.version})")
        if config.ads_codings is not None and ads_codebook is not None:
            ad_coding_rows, ad_coding_issues = read_content_codings(config.ads_codings, ad_items, ads_codebook)
            issues += list(ad_coding_issues)
            ads_codings_list = list(ad_coding_rows)
            sources.append(f"Ad codings: {config.ads_codings.name}")
        ad_owners = owners_in(ad_items)
        ops_sections.append(
            render_ads(
                own_label=config.store_id,
                ads=ad_items,
                cadences=[cadence(ad_items, o) for o in ad_owners],
                codings=(
                    [owner_coding(ad_items, ads_codings_list, ads_codebook, o) for o in ad_owners]
                    if ads_codebook is not None
                    else []
                ),
                ads_present=bool(ad_items),
            )
        )
    if config.policies is not None or config.stock is not None:
        policy_values: tuple[PolicyValue, ...] = ()
        if config.policies is not None:
            policy_read, policy_issues = read_policies(config.policies)
            policy_values = policy_read
            issues += list(policy_issues)
            sources.append(f"Policies: {config.policies.name}")
        stock_rows: tuple[tuple[str, str, datetime, bool, str], ...] = ()
        if config.stock is not None:
            stock_read, stock_issues = read_stock(config.stock)
            stock_rows = stock_read
            issues += list(stock_issues)
            sources.append(f"Stock snapshots: {config.stock.name}")
        policy_owners = sorted({p.owner for p in policy_values}, key=lambda o: (o != OWN, o))
        ops_sections.append(
            render_ops(
                own_label=config.store_id,
                policies=policy_values,
                stock=stock_series(stock_rows),
                owners=policy_owners,
            )
        )
    ops_section = "\n".join(ops_sections)

    all_observations = own_store + own_listings + peer_store + peer_listings
    store_rows = compare(own_store, peer_store)
    listing_results = compare_confirmed_listings(own_listings, peer_listings, matches)

    report_check = validate(all_observations, issues)
    scope = [
        f"Own store: {config.store_id}. Peer: {config.peer_label}.",
        f"Period: {config.period_start} to {config.period_end}. Marketplace: {config.marketplace}. "
        f"Currency: {config.currency}.",
        *(f"Source: {line}" for line in sources),
        "Peer confidence labels come from the peer file as supplied.",
        *(f"Column note: {issue.message}" for issue in issues if issue.code == "header_alias_used"),
    ]
    report = render_report(
        title=f"Know Your Rival: {config.store_id} vs {config.peer_label}",
        own_label=config.store_id,
        peer_label=config.peer_label,
        scope=scope,
        store_rows=store_rows,
        listing_results=listing_results,
        candidate_matches=[m for m in matches if m.status is MatchStatus.CANDIDATE],
        issues=report_check.issues,
    )
    if spec_section:
        report = report + "\n" + spec_section
    if pricing_section:
        report = report + "\n" + pricing_section
    if voc_section:
        report = report + "\n" + voc_section
    if workflow_section:
        report = report + "\n" + workflow_section
    if content_section:
        report = report + "\n" + content_section
    if ops_section:
        report = report + "\n" + ops_section
    return ComparisonResult(
        report=report,
        issues=report_check.issues,
        store_rows=tuple(store_rows),
        ok=report_check.ok,
        sources=sources,
    )
