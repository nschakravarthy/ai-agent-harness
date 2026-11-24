import type { UserCreate, UserResponse } from "../types";
import { request } from "./client";

export const register = (data: UserCreate) =>
  request<UserResponse>("/user/register", { method: "POST", body: data, auth: false });

export const login = (data: UserCreate) =>
  request<UserResponse>("/user/login", { method: "POST", body: data, auth: false });
