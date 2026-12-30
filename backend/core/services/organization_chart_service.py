from typing import Any, Dict, List, Optional

from core.models.organizations import Organization, Signer, SignerUnit, Unit
from core.utils.performance import query_debugger
from django.core.cache import cache
from django.db.models import Exists, OuterRef


class OrganizationChartService:
    """Service for generating organization chart data"""

    def get_org_chart(
        self,
        org_uid: Optional[str],
        parent_type: Optional[str] = None,
        parent_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Get one chart node and its direct children only.

        With no parent_type, returns the organization node and its direct
        children (top-level units and direct signers). With parent_type="unit",
        returns that unit and its direct children (signers and sub-units).
        """
        if not org_uid:
            raise ValueError("org_uid is required")

        org = Organization.objects.get(pk=org_uid)

        if parent_type == "unit":
            if not parent_id:
                raise ValueError("parent_id is required when parent_type is unit")
            unit = Unit.objects.get(pk=parent_id, organization=org)
            children = self._get_unit_children(unit)
            return {
                "node": self._serialize_unit(unit, has_children=bool(children)),
                "children": children,
            }

        children = self._get_organization_children(org)
        return {
            "node": {
                "id": org.uid,
                "type": "organization",
                "name": org.label,
                "title": "Organization",
                "has_children": bool(children),
            },
            "children": children,
        }

    @staticmethod
    def _serialize_unit(unit: Unit, has_children: bool) -> Dict[str, Any]:
        return {
            "id": unit.uid,
            "type": "unit",
            "name": unit.label,
            "title": "Unit",
            "has_children": has_children,
        }

    @staticmethod
    def _serialize_signer(
        signer: Signer,
        title: str,
        position_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        node = {
            "id": signer.uid,
            "type": "signer",
            "name": f"{signer.first_name} {signer.last_name}".strip(),
            "title": title,
            "has_children": False,
        }
        if position_id:
            node["position_id"] = position_id
        return node

    @staticmethod
    def _units_with_children(queryset):
        return queryset.annotate(
            has_children=Exists(Unit.objects.filter(parent=OuterRef("pk")))
            | Exists(SignerUnit.objects.filter(unit=OuterRef("pk")))
        )

    def _get_organization_children(self, org: Organization) -> List[Dict[str, Any]]:
        units = self._units_with_children(
            Unit.objects.filter(organization=org, parent__isnull=True)
        ).order_by("label")

        signers_with_units = SignerUnit.objects.filter(
            unit__organization=org
        ).values("signer_id")

        direct_signers = (
            Signer.objects.filter(organization=org)
            .exclude(uid__in=signers_with_units)
            .order_by("last_name", "first_name")
        )

        children = [
            self._serialize_unit(unit, has_children=unit.has_children)
            for unit in units
        ]
        children.extend(
            self._serialize_signer(signer, "Direct Signer")
            for signer in direct_signers
        )
        return children

    def _get_unit_children(self, unit: Unit) -> List[Dict[str, Any]]:
        signer_units = (
            SignerUnit.objects.filter(unit=unit)
            .select_related("signer", "position")
            .order_by("position__label", "signer__last_name", "signer__first_name")
        )

        child_units = self._units_with_children(
            Unit.objects.filter(parent=unit, organization=unit.organization)
        ).order_by("label")

        children = [
            self._serialize_signer(
                signer_unit.signer,
                signer_unit.position.label,
                position_id=signer_unit.position_id,
            )
            for signer_unit in signer_units
        ]
        children.extend(
            self._serialize_unit(child_unit, has_children=child_unit.has_children)
            for child_unit in child_units
        )
        return children

    @query_debugger
    def get_organization_chart_data(self, org_uid: Optional[str]) -> Dict[str, Any]:
        """Get hierarchical organization chart data for a specific organization"""
        if not org_uid:
            return {}

        # Check cache first
        cache_key = f"org_chart_{org_uid}"
        cached_data = cache.get(cache_key)
        if cached_data:
            return cached_data

        try:
            org = Organization.objects.get(pk=org_uid)

            # Create root node
            org_chart_data = {
                "id": org.uid,
                "name": org.label,
                "title": "Organization",
                "children": [],
                "relationships": [],  # Will collect ALL relationships
            }

            # Add direct organization signers (not associated with any unit)
            signers_with_units = (
                SignerUnit.objects.filter(unit__organization=org)
                .values_list("signer_id", flat=True)
                .distinct()
            )

            direct_signers = Signer.objects.filter(organization=org).exclude(
                pk__in=signers_with_units
            )

            for signer in direct_signers:
                org_chart_data["children"].append(
                    {
                        "id": signer.uid,
                        "name": f"{signer.first_name} {signer.last_name}",
                        "title": "Signer",
                        "className": "signer-node",
                    }
                )

                # This relationship is correct - direct connection to organization
                org_chart_data["relationships"].append(
                    {"from": org.uid, "to": signer.uid, "label": "Direct Signer"}
                )

            # Get top-level units (no parent)
            top_units = Unit.objects.filter(organization=org, parent__isnull=True)

            # Build unit tree recursively - now with all relationships collected
            all_relationships = []  # Collect all meaningful relationships
            for unit in top_units:
                unit_data, unit_relationships = self._build_unit_tree(unit)
                org_chart_data["children"].append(unit_data)
                all_relationships.extend(unit_relationships)

            # Add all unit-level relationships to org_chart_data
            org_chart_data["relationships"].extend(all_relationships)

            # Cache the result for 1 hour (adjust as needed)
            cache.set(cache_key, org_chart_data, 3600)
            return org_chart_data
        except Organization.DoesNotExist:
            return {}

    def _build_unit_tree(
        self, unit: Unit
    ) -> tuple[Dict[str, Any], List[Dict[str, Any]]]:
        """
        Helper function to build hierarchical unit tree
        Returns: (unit_data, relationships_list)
        """
        # Create unit node
        unit_data = {
            "id": unit.uid,
            "name": unit.label,
            "title": "Unit",
            "children": [],
        }

        # Track relationships separately
        relationships = []

        # Add signers as children
        for signer_unit in SignerUnit.objects.filter(unit=unit).select_related(
            "signer", "position"
        ):
            signer = signer_unit.signer
            position = signer_unit.position

            signer_node = {
                "id": signer.uid,
                "name": f"{signer.first_name} {signer.last_name}",
                "title": position.label,
                "className": "signer-node",
                "positionId": position.uid,  # Add position data
                "positionLabel": position.label,
            }

            unit_data["children"].append(signer_node)

            # Add meaningful relationship information between unit and signer
            relationships.append(
                {"from": unit.uid, "to": signer.uid, "label": position.label}
            )

        # Recursively add child units
        for child_unit in Unit.objects.filter(parent=unit):
            child_unit_data, child_relationships = self._build_unit_tree(child_unit)
            unit_data["children"].append(child_unit_data)

            # Add relationship between parent and child unit
            relationships.append(
                {"from": unit.uid, "to": child_unit.uid, "label": "Child Unit"}
            )

            # Add all relationships from child units
            relationships.extend(child_relationships)

        return unit_data, relationships
