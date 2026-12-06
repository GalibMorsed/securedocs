import type { DocumentPayload, DocumentRecord } from "../types/documents";
import { apiBlobRequest, apiRequest, ApiError, API_BASE_URL, getErrorMessage } from "./client";

export const MAX_UPLOAD_BYTES = Number(
  import.meta.env.VITE_MAX_UPLOAD_BYTES ?? 10 * 1024 * 1024,
);

const SUPPORTED_FILE_TYPES: Record<string, string> = {
  ".pdf": "application/pdf",
  ".txt": "text/plain",
  ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".tif": "image/tiff",
  ".tiff": "image/tiff",
};

export function validateSelectedFile(file: File): string | null {
  if (file.size === 0) return "Empty files cannot be uploaded.";
  if (file.size > MAX_UPLOAD_BYTES) {
    return `Choose a file smaller than ${formatBytes(MAX_UPLOAD_BYTES)}.`;
  }
  const extension = file.name.slice(file.name.lastIndexOf(".")).toLowerCase();
  const expectedType = SUPPORTED_FILE_TYPES[extension];
  if (!expectedType || file.type.toLowerCase() !== expectedType) {
    return "Choose a PDF, plain text, DOCX, PNG, JPEG, or TIFF file with a matching file type.";
  }
  return null;
}

export function listDocuments(organizationId: string, options: { offset?: number; limit?: number } = {}) {
  const params = new URLSearchParams();
  params.set("organization_id", organizationId);
  if (options.offset !== undefined) params.set("offset", String(options.offset));
  if (options.limit !== undefined) params.set("limit", String(options.limit));
  const query = params.size > 0 ? `?${params.toString()}` : "";
  return apiRequest<DocumentRecord[]>(`/documents${query}`);
}

export function createDocument(organizationId: string, payload: DocumentPayload) {
  return apiRequest<DocumentRecord>(`/documents?organization_id=${encodeURIComponent(organizationId)}`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

function scopedPath(id: string, organizationId: string, suffix = "") { return `/documents/${encodeURIComponent(id)}${suffix}?organization_id=${encodeURIComponent(organizationId)}`; }
export function updateDocument(id: string, organizationId: string, payload: Partial<DocumentPayload>) {
  return apiRequest<DocumentRecord>(scopedPath(id, organizationId), {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function deleteDocument(id: string, organizationId: string) {
  return apiRequest<void>(scopedPath(id, organizationId), {
    method: "DELETE",
  });
}

export function retryDocumentProcessing(id: string, organizationId: string) {
  return apiRequest<DocumentRecord>(scopedPath(id, organizationId, "/retry"), {
    method: "POST",
  });
}

export function uploadDocument(
  file: File,
  organizationId: string,
  description: string,
  onProgress: (percent: number) => void,
): Promise<DocumentRecord> {
  return new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    const formData = new FormData();
    formData.append("file", file, file.name);
    if (description.trim()) formData.append("description", description.trim());

    request.open("POST", `${API_BASE_URL}/documents/upload?organization_id=${encodeURIComponent(organizationId)}`);
    const token = window.sessionStorage.getItem("securedocs.accessToken");
    if (token) request.setRequestHeader("Authorization", `Bearer ${token}`);

    request.upload.onprogress = (event) => {
      if (event.lengthComputable && event.total > 0) {
        onProgress(Math.min(100, Math.round((event.loaded / event.total) * 100)));
      }
    };
    request.onload = () => {
      const body: unknown = parseJson(request.responseText);
      if (request.status >= 200 && request.status < 300) {
        resolve(body as DocumentRecord);
      } else {
        reject(
          new ApiError(
            request.status,
            getErrorMessage(body, `Upload failed with status ${request.status}`),
            body,
          ),
        );
      }
    };
    request.onerror = () => reject(new ApiError(0, "The upload connection failed. Please retry."));
    request.onabort = () => reject(new ApiError(0, "The upload was cancelled."));
    request.send(formData);
  });
}

export function downloadDocument(id: string, organizationId: string): Promise<Blob> {
  return apiBlobRequest(scopedPath(id, organizationId, "/download"));
}

export type DocumentGrant = { id: string; document_id: string; user_id: string; permission: "read" | "edit" | "manage" };
function permissionPath(id: string, organizationId: string) { return `/documents/${encodeURIComponent(id)}/permissions?organization_id=${encodeURIComponent(organizationId)}`; }
export function listDocumentAccess(id: string, organizationId: string) { return apiRequest<DocumentGrant[]>(permissionPath(id, organizationId)); }
export function grantDocumentAccess(id: string, organizationId: string, userId: string, permission: DocumentGrant["permission"]) {
  return apiRequest<DocumentGrant>(permissionPath(id, organizationId), { method: "POST", body: JSON.stringify({ user_id: userId, permission }) });
}
export function updateDocumentAccess(id: string, organizationId: string, grantId: string, userId: string, permission: DocumentGrant["permission"]) {
  return apiRequest<DocumentGrant>(`${permissionPath(id, organizationId).replace(/\?.*$/, "")}/${encodeURIComponent(grantId)}?organization_id=${encodeURIComponent(organizationId)}`, { method: "PATCH", body: JSON.stringify({ user_id: userId, permission }) });
}
export function revokeDocumentAccess(id: string, organizationId: string, grantId: string) {
  return apiRequest<void>(`${permissionPath(id, organizationId).replace(/\?.*$/, "")}/${encodeURIComponent(grantId)}?organization_id=${encodeURIComponent(organizationId)}`, { method: "DELETE" });
}

function parseJson(value: string): unknown {
  try {
    return JSON.parse(value) as unknown;
  } catch {
    return undefined;
  }
}

function formatBytes(value: number): string {
  if (value < 1024) return `${value} B`;
  let amount = value;
  let unit = -1;
  const units = ["KB", "MB", "GB"];
  do {
    amount /= 1024;
    unit += 1;
  } while (amount >= 1024 && unit < units.length - 1);
  return `${amount.toFixed(amount < 10 ? 1 : 0)} ${units[unit]}`;
}
