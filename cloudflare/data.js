import { WorkerEntrypoint } from "cloudflare:workers";

// Only the service binding can invoke this entrypoint.
export class SiteData extends WorkerEntrypoint {
  fetch(request) {
    return this.env.ASSETS.fetch(request);
  }
}

export default {
  fetch() {
    return new Response(null, { status: 404 });
  },
};
