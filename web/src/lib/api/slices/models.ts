// Dashboard API slice: models (derived from lib/api.ts).
import { fetchJSON, profileQuery } from "../client";
import type { ModelInfoResponse, ModelOptionsResponse, AuxiliaryModelsResponse, MoaConfigResponse, ModelAssignmentRequest, ModelAssignmentResponse } from "../types";

export const modelsSlice = {

  getModelInfo: () => fetchJSON<ModelInfoResponse>("/api/model/info"),


  getModelOptions: (profile?: string) =>
    fetchJSON<ModelOptionsResponse>(`/api/model/options${profileQuery(profile)}`),


  getAuxiliaryModels: () => fetchJSON<AuxiliaryModelsResponse>("/api/model/auxiliary"),


  getMoaModels: () => fetchJSON<MoaConfigResponse>("/api/model/moa"),


  saveMoaModels: (body: MoaConfigResponse) =>
    fetchJSON<MoaConfigResponse & { ok: boolean }>("/api/model/moa", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),


  setModelAssignment: (body: ModelAssignmentRequest) =>
    fetchJSON<ModelAssignmentResponse>("/api/model/set", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),
};
