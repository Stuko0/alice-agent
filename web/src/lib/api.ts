// Dashboard API client — domain slices composed into a single `api` object.
export * from "./api/client";
export * from "./api/types";
import { configSlice } from "./api/slices/config";
import { coreSlice } from "./api/slices/core";
import { cronSlice } from "./api/slices/cron";
import { diagnosticsSlice } from "./api/slices/diagnostics";
import { filesSlice } from "./api/slices/files";
import { messagingSlice } from "./api/slices/messaging";
import { modelsSlice } from "./api/slices/models";
import { oauthSlice } from "./api/slices/oauth";
import { pluginsSlice } from "./api/slices/plugins";
import { profilesSlice } from "./api/slices/profiles";
import { sessionsSlice } from "./api/slices/sessions";
import { skillsSlice } from "./api/slices/skills";
import { systemSlice } from "./api/slices/system";
import { toolsetsSlice } from "./api/slices/toolsets";

export const api = {
  ...configSlice,
  ...coreSlice,
  ...cronSlice,
  ...diagnosticsSlice,
  ...filesSlice,
  ...messagingSlice,
  ...modelsSlice,
  ...oauthSlice,
  ...pluginsSlice,
  ...profilesSlice,
  ...sessionsSlice,
  ...skillsSlice,
  ...systemSlice,
  ...toolsetsSlice,
};
