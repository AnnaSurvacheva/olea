import { cookies } from "next/headers";
import { localeCookie, resolveLocale } from "./index";

export async function requestLocale() {
  return resolveLocale((await cookies()).get(localeCookie)?.value);
}
