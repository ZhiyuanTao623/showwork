"""Query helpers for discussion counts (honest counts of readable posts only)."""

from __future__ import annotations

from django.db.models import Count, IntegerField, OuterRef, Prefetch, Subquery, Value
from django.db.models.functions import Coalesce

from discussion.models import Reply, Thread, Visibility


def readable_threads():
    return Thread.objects.filter(visibility=Visibility.VISIBLE, deleted_at__isnull=True)


def readable_replies():
    return Reply.objects.filter(visibility=Visibility.VISIBLE, deleted_at__isnull=True)


def annotate_discussion_count(discovery_qs):
    """Add ``discussion_count``: readable threads + replies across all versions."""
    threads = (
        readable_threads()
        .filter(version__discovery=OuterRef("pk"))
        .order_by()
        .values("version__discovery")
        .annotate(c=Count("pk"))
        .values("c")
    )
    replies = (
        readable_replies()
        .filter(thread__version__discovery=OuterRef("pk"))
        .order_by()
        .values("thread__version__discovery")
        .annotate(c=Count("pk"))
        .values("c")
    )
    return discovery_qs.annotate(
        discussion_count=Coalesce(Subquery(threads, output_field=IntegerField()), Value(0))
        + Coalesce(Subquery(replies, output_field=IntegerField()), Value(0))
    )


def annotate_version_counts(version_qs):
    threads = (
        readable_threads()
        .filter(version=OuterRef("pk"))
        .order_by()
        .values("version")
        .annotate(c=Count("pk"))
        .values("c")
    )
    replies = (
        readable_replies()
        .filter(thread__version=OuterRef("pk"))
        .order_by()
        .values("thread__version")
        .annotate(c=Count("pk"))
        .values("c")
    )
    return version_qs.annotate(
        thread_count=Coalesce(Subquery(threads, output_field=IntegerField()), Value(0)),
        reply_count=Coalesce(Subquery(replies, output_field=IntegerField()), Value(0)),
    )


def threads_for_version(version):
    return (
        version.threads.select_related("author", "material", "material__stored_file")
        .prefetch_related(
            Prefetch(
                "replies",
                queryset=Reply.objects.select_related("author", "parent", "parent__author").order_by(
                    "created_at", "id"
                ),
            )
        )
        .order_by("created_at", "id")
    )
