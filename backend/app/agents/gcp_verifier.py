"""Google Cloud Vertex AI and credit verification utilities for BizPilot."""
from __future__ import annotations

import logging
import os
from typing import Any, Dict

from app.config import settings

logger = logging.getLogger("bizpilot.gcp_verifier")

EXPECTED_PROJECT_ID = "bizpilot-516417"


def verify_gcp_setup(project_id: Optional[str] = None) -> Dict[str, Any]:
    """Verify Google Cloud project, ADC authentication, Vertex AI API status and billing readiness."""
    target_project = project_id or settings.google_cloud_project or EXPECTED_PROJECT_ID
    results: Dict[str, Any] = {
        "project_id": target_project,
        "location": settings.google_cloud_location,
        "enterprise_flag_enabled": os.environ.get("GOOGLE_GENAI_USE_ENTERPRISE", "").lower() in ("true", "1") or settings.google_genai_use_enterprise,
        "adc_detected": False,
        "vertex_api_ready": False,
        "credentials_source": None,
        "instructions": [],
        "warnings": [],
        "status": "pending",
    }

    # 1. Check project ID
    if target_project != EXPECTED_PROJECT_ID:
        results["warnings"].append(
            f"Configured project '{target_project}' differs from designated project '{EXPECTED_PROJECT_ID}'."
        )

    # 2. Check credentials (ADC or Service Account)
    sa_path = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
    if sa_path and os.path.exists(sa_path):
        results["adc_detected"] = True
        results["credentials_source"] = f"Service Account File: {sa_path}"
    else:
        try:
            import google.auth
            credentials, auth_project = google.auth.default()
            if credentials:
                results["adc_detected"] = True
                results["credentials_source"] = f"Application Default Credentials (ADC) for project '{auth_project}'"
        except Exception as exc:
            results["adc_detected"] = False
            results["instructions"].append(
                "Authenticate ADC locally: run 'gcloud auth application-default login' "
                f"or set GOOGLE_APPLICATION_CREDENTIALS to your service account key file."
            )

    # 3. Check Vertex AI Client
    if results["adc_detected"]:
        try:
            from google import genai
            client = genai.Client(
                vertexai=True,
                project=target_project,
                location=settings.google_cloud_location,
            )
            results["vertex_api_ready"] = True
            results["status"] = "ready"
        except Exception as exc:
            err = str(exc)
            results["vertex_api_ready"] = False
            results["status"] = "error"
            if "aiplatform.googleapis.com" in err or "not enabled" in err:
                results["instructions"].append(
                    f"Enable Vertex AI API: run 'gcloud services enable aiplatform.googleapis.com --project={target_project}'"
                )
            elif "billing" in err:
                results["instructions"].append(
                    f"Verify billing account and credits: visit https://console.cloud.google.com/billing?project={target_project}"
                )
            else:
                results["instructions"].append(f"Vertex AI initialization notice: {err}")
    else:
        results["status"] = "unauthenticated"
        results["instructions"].extend([
            f"1. Set active project: gcloud config set project {target_project}",
            f"2. Authenticate: gcloud auth application-default login",
            f"3. Enable Vertex API: gcloud services enable aiplatform.googleapis.com --project={target_project}",
            f"4. Verify Cloud Credits: check active trial/credits at https://console.cloud.google.com/billing?project={target_project}",
        ])

    return results
