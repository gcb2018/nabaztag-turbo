"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";

/** Sends the browser on to another page (the pages are plain files, so there is no server redirect). */
export function GoTo({ href }: { href: string }) {
  const router = useRouter();
  useEffect(() => { router.replace(href); }, [router, href]);
  return null;
}
