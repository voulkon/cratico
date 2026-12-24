import time

import requests
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.auth import get_user_model
from django.http import JsonResponse
from django.views.decorators.http import require_GET
from loguru import logger
from opentelemetry import trace
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response

CustomUser = get_user_model()

MAX_DEBUG_DELAY_SECONDS = 10


@api_view(["GET"])
@permission_classes([IsAdminUser])
def test_tracing(request):
    """
    Test basic OpenTelemetry tracing functionality.

    WHAT IT DOES:
    - Creates a manual span called "debug-test-span"
    - Tests database query (CustomUser.objects.count()) - auto-traced by psycopg2 instrumentation
    - Tests external HTTP call to httpbin.org - auto-traced by requests instrumentation
    - Sets custom attributes on spans for debugging

    HOW TO CHECK IN JAEGER:
    1. Run: curl http://localhost:8000/api/debug-tracing/test-tracing/
    2. Go to http://localhost:16686
    3. Select service: "diavgeia-django"
    4. Look for operation: "GET /api/debug-tracing/test-tracing/"
    5. Click on the trace to see:
       - Main span with attributes: debug.test, debug.method, debug.path
       - Database query span (auto-generated) showing SQL execution time
       - HTTP request span (auto-generated) showing external API call
    """
    try:
        tracer = trace.get_tracer(__name__)

        with tracer.start_as_current_span("debug-test-span") as span:
            span.set_attribute("debug.test", "hello")
            span.set_attribute("debug.method", request.method)
            span.set_attribute("debug.path", request.path)

            # Test database query with CustomUser - this creates auto-traced SQL spans
            user_count = CustomUser.objects.count()
            span.set_attribute("debug.user_count", user_count)

            # Test external HTTP call - this creates auto-traced HTTP spans
            try:
                response = requests.get("https://httpbin.org/delay/1", timeout=5)
                span.set_attribute("debug.external_call", response.status_code)
            except Exception as e:
                span.set_attribute("debug.external_error", str(e))

        return Response(
            {
                "status": "success",
                "message": "Tracing test completed",
                "users_count": user_count,
                "method": request.method,
                "path": request.path,
                "user_model": CustomUser.__name__,
            }
        )

    except Exception as e:
        logger.error(f"Tracing test failed: {e}")
        return Response({"status": "error", "error": str(e)}, status=500)


@api_view(["GET"])
@permission_classes([IsAdminUser])
def debug_environment(request):
    """
    Check OpenTelemetry environment variables and Jaeger connectivity.

    WHAT IT DOES:
    - Shows environment variables (JAEGER_HOST, JAEGER_PORT, etc.)
    - Tests network connectivity to Jaeger collector
    - Helps diagnose why traces might not be appearing

    HOW TO CHECK IN JAEGER:
    1. Run: curl http://localhost:8000/api/debug-tracing/environment/
    2. Check the response - if connectivity shows "connected", Jaeger is reachable
    3. If traces still don't appear, check:
       - Environment variables are set correctly
       - Jaeger container is running (docker ps | grep jaeger)
       - No firewall blocking port 4317
    """
    import os
    import socket

    env_vars = {
        "JAEGER_HOST": os.getenv("JAEGER_HOST", "not-set"),
        "JAEGER_PORT": os.getenv("JAEGER_PORT", "not-set"),
        "DJANGO_SETTINGS_MODULE": os.getenv("DJANGO_SETTINGS_MODULE", "not-set"),
        "OTEL_SERVICE_NAME": os.getenv("OTEL_SERVICE_NAME", "not-set"),
    }

    # Test network connectivity
    connectivity = {}
    jaeger_host = os.getenv("JAEGER_HOST", "jaeger")
    jaeger_port = int(os.getenv("JAEGER_PORT", "4317"))

    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(5)
        result = sock.connect_ex((jaeger_host, jaeger_port))
        sock.close()
        connectivity[f"{jaeger_host}:{jaeger_port}"] = (
            "connected" if result == 0 else f"failed-{result}"
        )
    except Exception as e:
        connectivity[f"{jaeger_host}:{jaeger_port}"] = f"error-{str(e)}"

    return Response(
        {
            "environment": env_vars,
            "connectivity": connectivity,
            "hostname": socket.gethostname(),
            "timestamp": time.time(),
        }
    )


@api_view(["POST"])
@permission_classes([IsAdminUser])
def test_celery_tracing(request):
    """
    Test Celery task tracing by triggering a real registered task.

    WHAT IT DOES:
    - Triggers a properly registered Celery task with tracing
    - Task creates nested spans to show worker activity
    - Shows task execution, timing, and completion in traces

    HOW TO CHECK IN JAEGER:
    1. Run: curl -X POST http://localhost:8000/api/debug-tracing/test-celery/
    2. Wait 10-15 seconds for task to complete
    3. Go to http://localhost:16686
    4. Select service: "diavgeia-celery" (not diavgeia-django!)
    5. Look for operation: "celery-test-task"
    6. You should see:
       - Task execution span with duration ~3 seconds
       - Nested spans: task-initialization, task-main-work, task-cleanup
       - Custom attributes: task.name, task.delay, task.id, task.status
       - Any errors if task failed
    """
    try:
        try:
            delay_seconds = (
                int(request.data.get("delay", 3)) if hasattr(request, "data") else 3
            )
        except (TypeError, ValueError):
            return Response(
                {"status": "error", "error": "delay must be an integer"},
                status=400,
            )
        delay_seconds = max(0, min(delay_seconds, MAX_DEBUG_DELAY_SECONDS))

        # Import the properly registered task
        from api.tasks.debug_tracing import test_tracing_task

        # Trigger the task
        task = test_tracing_task.delay(delay_seconds)

        return Response(
            {
                "status": "task_triggered",
                "task_id": task.id,
                "task_name": "test_tracing_task",
                "delay_seconds": delay_seconds,
                "message": f"Check Jaeger for celery traces in ~{delay_seconds + 5} seconds",
            }
        )

    except Exception as e:
        return Response(
            {
                "status": "error",
                "error": str(e),
                "details": "Make sure the Celery worker is running and can import api.tasks",
            },
            status=500,
        )


@staff_member_required
@require_GET
def test_error_tracing(request):
    """
    Test error tracing by simulating and handling exceptions.

    WHAT IT DOES:
    - Creates a span and simulates a ZeroDivisionError
    - Records the exception in the span
    - Sets span status to ERROR
    - Shows proper error handling in traces

    HOW TO CHECK IN JAEGER:
    1. Run: curl http://localhost:8000/api/debug-tracing/test-error/
    2. Go to http://localhost:16686
    3. Select service: "diavgeia-django"
    4. Look for operation: "error-test-span"
    5. Click on the trace to see:
       - Red/error indicator on the span
       - Exception details in the span
       - Custom attributes: test.error_type, error.handled
    """
    try:
        tracer = trace.get_tracer(__name__)

        with tracer.start_as_current_span("error-test-span") as span:
            span.set_attribute("test.error_type", "simulated")

            # Simulate an error
            try:
                1 / 0
            except ZeroDivisionError as e:
                span.record_exception(e)
                span.set_status(trace.StatusCode.ERROR)
                span.set_attribute("error.handled", True)

        return JsonResponse(
            {"status": "error_simulated", "message": "Check Jaeger for error traces"}
        )

    except Exception as e:
        return JsonResponse({"status": "error", "error": str(e)}, status=500)


@staff_member_required
@require_GET
def test_nested_tracing(request):
    """
    Test nested spans to show parent-child relationships in traces.

    WHAT IT DOES:
    - Creates a parent span "parent-operation"
    - Creates nested spans: "database-operations" and "processing"
    - Shows how spans relate to each other hierarchically
    - Demonstrates timing breakdown across operations

    HOW TO CHECK IN JAEGER:
    1. Run: curl http://localhost:8000/api/debug-tracing/test-nested/
    2. Go to http://localhost:16686
    3. Select service: "diavgeia-django"
    4. Look for operation: "parent-operation"
    5. Click on the trace to see:
       - Parent span with total duration
       - Child spans indented under parent
       - Timing for each nested operation
       - Custom attributes on each span level
    """
    try:
        tracer = trace.get_tracer(__name__)

        with tracer.start_as_current_span("parent-operation") as parent_span:
            parent_span.set_attribute("operation.type", "nested_test")

            # Simulate some work
            time.sleep(0.5)

            # Nested span for database operations with CustomUser
            with tracer.start_as_current_span("database-operations") as db_span:
                user_count = CustomUser.objects.count()
                db_span.set_attribute("users.queried", user_count)

            # Another nested span
            with tracer.start_as_current_span("processing") as proc_span:
                processed_data = list(range(user_count))
                proc_span.set_attribute("data.processed", len(processed_data))

        return JsonResponse(
            {
                "status": "nested_test_complete",
                "users_processed": len(processed_data),
                "user_model": CustomUser.__name__,
                "message": "Check Jaeger for nested span structure",
            }
        )

    except Exception as e:
        return JsonResponse({"status": "error", "error": str(e)}, status=500)


# Add this enhanced version to see more spans
@api_view(["GET"])
@permission_classes([IsAdminUser])
def test_tracing_verbose(request):
    """Enhanced tracing test with more visible operations"""
    try:
        tracer = trace.get_tracer(__name__)

        with tracer.start_as_current_span("verbose-test-main") as main_span:
            main_span.set_attribute("test.type", "verbose")
            main_span.set_attribute("request.method", request.method)

            # Force multiple database operations
            with tracer.start_as_current_span("database-operations") as db_span:
                # Multiple queries to make DB activity more visible
                user_count = CustomUser.objects.count()
                list(CustomUser.objects.all()[:3])  # DB activity for tracing

                db_span.set_attribute("users.total", user_count)
                db_span.set_attribute("queries.executed", 2)

            # Force HTTP operations
            with tracer.start_as_current_span("external-calls") as http_span:
                try:
                    # Multiple HTTP calls
                    response1 = requests.get("https://httpbin.org/uuid", timeout=3)
                    response2 = requests.get("https://httpbin.org/ip", timeout=3)

                    http_span.set_attribute("http.calls", 2)
                    http_span.set_attribute("http.status1", response1.status_code)
                    http_span.set_attribute("http.status2", response2.status_code)
                except Exception as e:
                    http_span.set_attribute("http.error", str(e))

            # Simulate processing time
            with tracer.start_as_current_span("processing") as proc_span:
                time.sleep(0.1)  # Make it visible
                proc_span.set_attribute("processing.duration_ms", 100)

        return Response(
            {
                "status": "verbose_test_complete",
                "message": "Check Jaeger for detailed trace breakdown",
            }
        )

    except Exception as e:
        return Response({"status": "error", "error": str(e)}, status=500)


@api_view(["GET"])
@permission_classes([IsAdminUser])
def force_trace_export(request):
    """
    Force a trace export to verify Jaeger connectivity.

    WHAT IT DOES:
    - Creates multiple spans with explicit attributes
    - Forces immediate export (bypasses batching)
    - Tests if traces reach Jaeger

    HOW TO CHECK:
    1. Run: curl http://localhost:8000/api/debug-tracing/force-export/
    2. Check Jaeger immediately (no delay)
    3. Should see "force-export-test" operation
    """
    try:
        from opentelemetry import trace

        tracer = trace.get_tracer(__name__)

        # Create a span with rich data
        with tracer.start_as_current_span("force-export-test") as span:
            span.set_attribute("test.type", "forced_export")
            span.set_attribute("test.timestamp", int(time.time()))
            span.set_attribute("test.service", "diavgeia-django")
            span.set_attribute("request.method", request.method)
            span.set_attribute("request.path", request.path)

            # Add some nested spans
            with tracer.start_as_current_span("nested-operation-1") as nested1:
                nested1.set_attribute("operation.id", 1)
                time.sleep(0.1)

                with tracer.start_as_current_span("nested-operation-2") as nested2:
                    nested2.set_attribute("operation.id", 2)
                    time.sleep(0.1)

            # Add event
            span.add_event("test.event", {"message": "Force export test completed"})

        # Force immediate export by getting the provider and flushing
        provider = trace.get_tracer_provider()
        if hasattr(provider, "_active_span_processor"):
            provider._active_span_processor.force_flush(timeout_millis=5000)

        return Response(
            {
                "status": "force_export_complete",
                "message": "Check Jaeger immediately - traces should appear without delay",
                "service_name": "diavgeia-django",
                "timestamp": int(time.time()),
            }
        )

    except Exception as e:
        logger.error(f"Force export failed: {e}")
        return Response({"status": "error", "error": str(e)}, status=500)


@api_view(["POST"])
@permission_classes([IsAdminUser])
def test_simple_task(request):
    """
    Test simple Celery task to verify basic worker functionality.

    WHAT IT DOES:
    - Triggers a simple registered Celery task
    - Task runs for 1 second with basic tracing
    - Good for testing basic Celery connectivity

    HOW TO CHECK IN JAEGER:
    1. Run: curl -X POST http://localhost:8000/api/debug-tracing/test-simple-task/
    2. Wait 5 seconds for task to complete
    3. Go to http://localhost:16686
    4. Select service: "diavgeia-celery"
    5. Look for operation: "simple-celery-task"
    """
    try:
        from api.tasks.debug_tracing import test_simple_task

        message = (
            request.data.get("message", "Hello from Django!")
            if hasattr(request, "data")
            else "Hello from Django!"
        )

        # Trigger the simple task
        task = test_simple_task.delay(message)

        return Response(
            {
                "status": "task_triggered",
                "task_id": task.id,
                "task_name": "test_simple_task",
                "message": "Simple task triggered successfully",
            }
        )

    except Exception as e:
        return Response({"status": "error", "error": str(e)}, status=500)
