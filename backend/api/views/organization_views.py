from api.permissions import PublicReadOnly
from core.models.organizations import Organization, Unit
from core.services.organization_chart_service import OrganizationChartService
from drf_yasg import openapi
from drf_yasg.utils import swagger_auto_schema
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response


@swagger_auto_schema(
    method="get",
    manual_parameters=[
        openapi.Parameter(
            "org_uid",
            openapi.IN_QUERY,
            description="Organization unique identifier",
            type=openapi.TYPE_STRING,
            required=True,
        ),
        openapi.Parameter(
            "parent_type",
            openapi.IN_QUERY,
            description="Node type whose children are requested",
            type=openapi.TYPE_STRING,
            enum=["organization", "unit"],
            required=False,
        ),
        openapi.Parameter(
            "parent_id",
            openapi.IN_QUERY,
            description="UID of the parent node",
            type=openapi.TYPE_STRING,
            required=False,
        ),
    ],
)
@api_view(["GET"])
@permission_classes([PublicReadOnly])
def organization_chart_api(request):
    """Return one organization chart node and its direct children."""
    org_uid = request.GET.get("org_uid")
    if not org_uid:
        return Response(
            {"error": "org_uid is required"},
            status=status.HTTP_400_BAD_REQUEST,
        )

    parent_type = request.GET.get("parent_type")
    parent_id = request.GET.get("parent_id")

    if parent_type and parent_type not in ("organization", "unit"):
        return Response(
            {"error": "parent_type must be 'organization' or 'unit'"},
            status=status.HTTP_400_BAD_REQUEST,
        )
    if parent_type == "unit" and not parent_id:
        return Response(
            {"error": "parent_id is required when parent_type is 'unit'"},
            status=status.HTTP_400_BAD_REQUEST,
        )

    chart_service = OrganizationChartService()
    try:
        data = chart_service.get_org_chart(
            org_uid,
            parent_type=parent_type,
            parent_id=parent_id,
        )
    except Organization.DoesNotExist:
        return Response(
            {"error": f"Organization not found: {org_uid}"},
            status=status.HTTP_404_NOT_FOUND,
        )
    except Unit.DoesNotExist:
        return Response(
            {"error": f"Unit not found: {parent_id}"},
            status=status.HTTP_404_NOT_FOUND,
        )
    except ValueError as exc:
        return Response(
            {"error": str(exc)},
            status=status.HTTP_400_BAD_REQUEST,
        )

    return Response(data)
