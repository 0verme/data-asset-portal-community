from uuid import UUID

from fastapi import APIRouter, Depends, Query

from ...contracts.manual_governance import RegistrationId
from ...contracts.mapping_reference import MappingReferenceInput
from ...db.mapping_reference import reference
from ...services.mapping_reference import MappingReferenceService
from ..dependencies import require_authenticated, require_permission


def register_mapping_reference_routes(app):
    router = APIRouter(prefix="/api", tags=["mapping-references"], dependencies=[
        Depends(require_authenticated), Depends(require_permission("asset:read")),
        Depends(require_permission("code_table:read")), Depends(require_permission("field_mapping:read")),
    ])
    service = MappingReferenceService()
    forward = "/field-mappings/fields/{field_pk}/references"
    reverse = "/manual-code-tables/registrations/{table_id}"
    write = [Depends(require_permission("field_mapping:write"))]

    @router.get(forward)
    def references(field_pk: RegistrationId, page: int = Query(1, ge=1), pageSize: int = Query(20, ge=1, le=100)):
        return service.forward(field_pk, page, pageSize)

    @router.put(forward + "/{reference_id}", dependencies=write)
    def attach(field_pk: RegistrationId, reference_id: UUID, body: MappingReferenceInput):
        return {"id": service.attach(field_pk, str(reference_id), body)}

    @router.delete(forward + "/{reference_id}", dependencies=write)
    def revoke(field_pk: RegistrationId, reference_id: UUID):
        service.revoke(field_pk, str(reference_id))
        return {"id": str(reference_id)}

    @router.get(reverse + "/mapping-references")
    def reverse_lookup(
        table_id: RegistrationId,
        fieldId: RegistrationId | None = None,
        standardVersionId: RegistrationId | None = None,
        page: int = Query(1, ge=1),
        pageSize: int = Query(20, ge=1, le=100),
    ):
        conditions = [reference.c.table_id == table_id]
        if fieldId is not None:
            conditions.append(reference.c.field_id == fieldId)
        if standardVersionId is not None:
            conditions.append(reference.c.standard_version_id == standardVersionId)
        return service.items(*conditions, page=page, size=pageSize)

    @router.get(reverse + "/lineage-links", dependencies=[Depends(require_permission("lineage:read"))])
    def lineage_links(table_id: RegistrationId):
        return service.lineage(table_id)

    app.include_router(router)
