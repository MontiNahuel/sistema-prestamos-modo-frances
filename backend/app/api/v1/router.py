from fastapi import APIRouter
from app.features.auth.controller import router as auth_router
from app.features.sso.controller import router as sso_router
from app.features.personas.controller import router as personas_router
from app.features.simulaciones.controller import router as simulaciones_router
from app.features.motores.controller import router as motores_router
from app.features.lineas.controller import router as lineas_router
from app.features.prestamos.controller import router as prestamos_router
from app.features.auditoria.controller import router as auditoria_router
from app.features.presentaciones_bapro.controller import router as presentaciones_bapro_router
from app.features.presentaciones_bna.controller import router as presentaciones_bna_router
from app.features.empresas.controller import router as empresas_router
from app.features.respuestas_bancarias.controller import router as respuestas_router
from app.features.cuotas_coopya.controller import router as cuotas_coopya_router
from app.features.cuotas_sociales.controller import router as cuotas_sociales_router
from app.features.reportes_extra.controller import router as reportes_extra_router
from app.features.revisar_cobrados.controller import router as revisar_cobrados_router
from app.features.cuotas_sociales.proyeccion import router as proyeccion_cuota_social_router
from app.features.filtros_masivos.controller import router as filtros_masivos_router
from app.features.presentaciones_reporte.controller import router as presentaciones_reporte_router
from app.features.imputaciones.controller import router as imputaciones_router
from app.features.imputaciones.historial_controller import router as historial_imputaciones_router

router = APIRouter()

router.include_router(auth_router)
router.include_router(sso_router)
router.include_router(personas_router)
router.include_router(simulaciones_router)
router.include_router(motores_router)
router.include_router(lineas_router)
router.include_router(prestamos_router)
router.include_router(auditoria_router)
router.include_router(presentaciones_bapro_router)
router.include_router(presentaciones_bna_router)
router.include_router(empresas_router)
router.include_router(respuestas_router)
router.include_router(cuotas_sociales_router)
router.include_router(reportes_extra_router)
router.include_router(cuotas_coopya_router)
router.include_router(revisar_cobrados_router)
router.include_router(proyeccion_cuota_social_router)
router.include_router(filtros_masivos_router)
router.include_router(presentaciones_reporte_router)
router.include_router(imputaciones_router)
router.include_router(historial_imputaciones_router)
