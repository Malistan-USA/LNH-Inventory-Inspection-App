// Who is signed in. Pages call isAdmin() to show or hide admin buttons.
import { apiGet, apiPost } from "./api.js";

let user = null;

export const currentUser = () => user;
export const isAdmin = () => user?.role === "admin";

export async function loadUser() {
  user = await apiGet("/auth/me");
  return user;
}

export async function signIn(userId, pin) {
  user = await apiPost("/auth/login", { user_id: userId, pin });
  return user;
}

export async function signOut() {
  await apiPost("/auth/logout");
  user = null;
}
