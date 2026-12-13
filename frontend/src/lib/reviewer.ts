/** The signed-in reviewer as the workspace shows them. The session itself is an HttpOnly cookie (Prompt 22,
 * Step 2), so `token` is empty unless the shared demo token is used (DEMO_MODE only). */
export type ReviewerSession = { token: string; name: string; role?: string; reg_no?: string | null; demo?: boolean };
