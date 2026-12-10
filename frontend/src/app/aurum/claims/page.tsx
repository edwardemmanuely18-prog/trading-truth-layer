"use client";

import { browserFetch } from "../../../lib/api";

import { useEffect, useState } from "react";
import AurumNav from "../../../components/AurumNav";

export default function ClaimsPage() {
  const [claims, setClaims] =
    useState<any[]>([]);

  useEffect(() => {
    browserFetch("/api/aurum/claims", { method: "GET", cache: "no-store" })
      .then(async (r) => {
        const data = await r.json();

        if (Array.isArray(data)) {
          setClaims(data);
        } else {
          setClaims([]);
        }
      })
      .catch(() => {
        setClaims([]);
      });
  }, []);

  return (
    <main className="p-8">
      <h1 className="text-4xl font-bold mb-4">
        Claim Registry
      </h1>

      <AurumNav />

      <table className="w-full border mt-8">
        <thead>
          <tr>
            <th>ID</th>
            <th>Workspace</th>
            <th>Name</th>
            <th>Status</th>
            <th>Visibility</th>
          </tr>
        </thead>

        <tbody>
          {claims.map((c) => (
            <tr key={c.id}>
              <td>{c.id}</td>
              <td>{c.workspace_id}</td>
              <td>{c.name}</td>
              <td>{c.status}</td>
              <td>{c.visibility}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </main>
  );
}
