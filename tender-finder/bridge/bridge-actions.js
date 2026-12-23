import { actions } from "../core.js";
export const registerActions = r => actions.forEach(a => r.register({ ...a, availability: "bridge", callerOrigins: ["*"] }));
