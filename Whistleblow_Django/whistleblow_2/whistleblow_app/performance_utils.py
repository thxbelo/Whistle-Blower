"""
Performance Optimization Utilities for Whistleblower System
===========================================================

This module contains caching strategies, query optimizations,
and performance monitoring utilities.
"""

from django.core.cache import cache
from django.db import connection
from functools import wraps
import time
import logging

logger = logging.getLogger(__name__)


# ==================== CACHING DECORATORS ====================

def cache_result(timeout=300, key_prefix=''):
    """
    Cache decorator for view functions and expensive operations

    Usage:
        @cache_result(timeout=600, key_prefix='dashboard')
        def expensive_function(param1, param2):
            # expensive computation
            return result

    Args:
        timeout: Cache timeout in seconds (default: 5 minutes)
        key_prefix: Prefix for cache key
    """
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            # Build cache key from function name and arguments
            cache_key = f"{key_prefix}:{func.__name__}:{str(args)}:{str(kwargs)}"

            # Try to get from cache
            result = cache.get(cache_key)

            if result is None:
                # Not in cache, compute and store
                result = func(*args, **kwargs)
                cache.set(cache_key, result, timeout)
                logger.debug(f"Cache MISS for {cache_key}")
            else:
                logger.debug(f"Cache HIT for {cache_key}")

            return result
        return wrapper
    return decorator


def invalidate_cache(key_pattern):
    """
    Invalidate cache entries matching a pattern.
    Requires Redis (django-redis); falls back to a no-op with a warning when
    using LocMemCache so the application never crashes without Redis.

    Usage:
        invalidate_cache('dashboard:*')
    """
    try:
        cache.delete_pattern(key_pattern)
        logger.info(f"Cache invalidated for pattern: {key_pattern}")
    except AttributeError:
        # LocMemCache (fallback when Redis is unavailable) does not support
        # pattern-based deletion.  Log a warning and continue — the cached
        # data will expire on its own via TTL.
        logger.warning(
            f"Cache backend does not support delete_pattern (pattern: {key_pattern}). "
            "Start Redis to enable pattern-based cache invalidation."
        )


# ==================== QUERY OPTIMIZATION ====================

class QueryOptimizer:
    """
    Query optimization utilities and best practices
    """

    @staticmethod
    def optimize_report_queries():
        """
        Best practices for report queries:

        1. Always use select_related() for ForeignKey and OneToOneField
        2. Use prefetch_related() for ManyToMany and reverse ForeignKey
        3. Use only() or defer() to limit fields
        4. Use values() or values_list() when you only need specific fields
        5. Use exists() instead of count() when checking if queryset has items
        6. Use iterator() for large querysets to avoid caching
        """
        pass

    @staticmethod
    def get_optimized_reports_queryset():
        """
        Example of optimized queryset for reports

        Returns an optimized queryset with related objects pre-fetched
        """
        from .models import AuditReport

        return AuditReport.objects.select_related(
            'assigned_agent',
            'originating_report'
        ).prefetch_related(
            'feedback_history',
            'auditmessage_set'
        ).exclude(
            status='draft'
        )


# ==================== PERFORMANCE MONITORING ====================

class PerformanceMonitor:
    """
    Performance monitoring and profiling utilities
    """

    @staticmethod
    def log_query_performance(func):
        """
        Decorator to log query count and execution time

        Usage:
            @log_query_performance
            def my_view(request):
                # view logic
                return response
        """
        @wraps(func)
        def wrapper(*args, **kwargs):
            # Reset query log
            initial_queries = len(connection.queries)
            start_time = time.time()

            # Execute function
            result = func(*args, **kwargs)

            # Calculate metrics
            end_time = time.time()
            final_queries = len(connection.queries)
            query_count = final_queries - initial_queries
            execution_time = end_time - start_time

            logger.info(
                f"Performance: {func.__name__} | "
                f"Queries: {query_count} | "
                f"Time: {execution_time:.2f}s"
            )

            # Log slow queries (> 100ms)
            if execution_time > 0.1:
                logger.warning(
                    f"SLOW OPERATION: {func.__name__} took {execution_time:.2f}s"
                )

            return result
        return wrapper

    @staticmethod
    def get_slow_queries(threshold_ms=100):
        """
        Get queries that took longer than threshold

        Args:
            threshold_ms: Threshold in milliseconds (default: 100ms)

        Returns:
            List of slow queries with execution time
        """
        slow_queries = []
        for query in connection.queries:
            time_ms = float(query['time']) * 1000
            if time_ms > threshold_ms:
                slow_queries.append({
                    'sql': query['sql'],
                    'time_ms': time_ms
                })
        return slow_queries


# ==================== DATABASE OPTIMIZATION ====================

class DatabaseOptimizer:
    """
    Database-level optimization recommendations
    """

    @staticmethod
    def get_optimization_recommendations():
        """
        Returns database optimization recommendations
        """
        recommendations = [
            "1. Regularly run VACUUM (PostgreSQL) or OPTIMIZE TABLE (MySQL)",
            "2. Monitor and update table statistics for query planner",
            "3. Use connection pooling (django-db-connection-pool)",
            "4. Enable query caching in database configuration",
            "5. Set up read replicas for read-heavy operations",
            "6. Use database-level caching (Redis/Memcached)",
            "7. Monitor slow query log and optimize problematic queries",
            "8. Implement pagination for large result sets",
            "9. Use database triggers for complex data integrity",
            "10. Regular backup and maintenance schedules"
        ]
        return recommendations


# ==================== FRONTEND OPTIMIZATION ====================

class FrontendOptimizer:
    """
    Frontend optimization recommendations
    """

    @staticmethod
    def get_optimization_checklist():
        """
        Returns frontend optimization checklist
        """
        checklist = [
            "✓ Minify JavaScript and CSS files",
            "✓ Compress images (WebP format preferred)",
            "✓ Enable Gzip/Brotli compression on server",
            "✓ Use CDN for static assets (Chart.js, Font Awesome)",
            "✓ Implement lazy loading for images and charts",
            "✓ Reduce DOM size (virtualize long lists)",
            "✓ Use service workers for offline caching",
            "✓ Implement HTTP/2 server push",
            "✓ Defer non-critical JavaScript",
            "✓ Use CSS sprites for icons",
            "✓ Enable browser caching headers",
            "✓ Minimize third-party scripts"
        ]
        return checklist


# ==================== CACHE WARMING ====================

def warm_cache():
    """
    Pre-populate cache with frequently accessed data
    Should be called on application startup or via cron job
    """
    from .models import AnonymousReport, AuditReport, User
    from django.db.models import Count, Q

    logger.info("Starting cache warming...")

    try:
        # Cache total counts
        total_reports = AnonymousReport.objects.count()
        cache.set('stats:total_reports', total_reports, timeout=3600)

        # Cache status counts
        status_counts = AuditReport.objects.exclude(status='draft').aggregate(
            pending=Count('pk', filter=Q(status='pending')),
            investigating=Count('pk', filter=Q(status='investigating')),
            resolved=Count('pk', filter=Q(status='resolved'))
        )
        cache.set('stats:status_counts', status_counts, timeout=3600)

        # Cache auditor count
        auditor_count = User.objects.filter(groups__name='Auditors').count()
        cache.set('stats:auditor_count', auditor_count, timeout=3600)

        logger.info("Cache warming completed successfully")

    except Exception as e:
        logger.error(f"Error warming cache: {str(e)}")


# ==================== PERFORMANCE TESTING ====================

def run_performance_tests():
    """
    Run basic performance tests and return results
    """
    results = {
        'database': test_database_performance(),
        'cache': test_cache_performance(),
        'queries': analyze_query_patterns()
    }
    return results


def test_database_performance():
    """Test database connection and query performance"""
    from .models import AnonymousReport
    import time

    start = time.time()
    count = AnonymousReport.objects.count()
    end = time.time()

    return {
        'count_query_time_ms': (end - start) * 1000,
        'total_reports': count,
        'status': 'OK' if (end - start) < 0.1 else 'SLOW'
    }


def test_cache_performance():
    """Test cache read/write performance"""
    import time

    # Test cache write
    start = time.time()
    cache.set('test_key', 'test_value', timeout=60)
    write_time = time.time() - start

    # Test cache read
    start = time.time()
    value = cache.get('test_key')
    read_time = time.time() - start

    # Cleanup
    cache.delete('test_key')

    return {
        'write_time_ms': write_time * 1000,
        'read_time_ms': read_time * 1000,
        'status': 'OK' if (read_time < 0.01 and write_time < 0.01) else 'SLOW'
    }


def analyze_query_patterns():
    """Analyze common query patterns and provide recommendations"""
    query_count = len(connection.queries)

    # Analyze for N+1 queries
    n_plus_one_detected = False
    similar_queries = {}

    for query in connection.queries:
        sql = query['sql']
        # Simple pattern matching for similar queries
        base_query = sql.split('WHERE')[0] if 'WHERE' in sql else sql
        similar_queries[base_query] = similar_queries.get(base_query, 0) + 1

    # If same query executed many times, likely N+1
    for base, count in similar_queries.items():
        if count > 5:
            n_plus_one_detected = True
            break

    return {
        'total_queries': query_count,
        'n_plus_one_detected': n_plus_one_detected,
        'recommendation': 'Use select_related() or prefetch_related()' if n_plus_one_detected else 'Queries look optimized'
    }


# ==================== USAGE EXAMPLES ====================

"""
USAGE EXAMPLES:

1. Caching expensive function:

   from whistleblow_app.performance_utils import cache_result

   @cache_result(timeout=600, key_prefix='analytics')
   def get_analytics_data():
       # expensive computation
       return data

2. Monitoring query performance:

   from whistleblow_app.performance_utils import PerformanceMonitor

   @PerformanceMonitor.log_query_performance
   def my_view(request):
       # view logic
       return response

3. Warming cache on startup (in apps.py ready()):

   from whistleblow_app.performance_utils import warm_cache
   warm_cache()

4. Getting performance recommendations:

   from whistleblow_app.performance_utils import DatabaseOptimizer
   recommendations = DatabaseOptimizer.get_optimization_recommendations()
"""
