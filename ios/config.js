// The chat service. Same address as client/transport.py.
// A copy served from localhost talks to a Server 4 behind the same local proxy instead.
export const ENDPOINT = ["localhost", "127.0.0.1"].includes(location.hostname)
  ? `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`
  : "wss://vps-5510.onecom-cloud.one/ws";
