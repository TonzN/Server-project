// The chat service, on the address this page was opened from. Every address needs /ws in Nginx,
// connect-src in index.html and an entry in mobile_origin or mobile_extra_origins on the server.
export const ENDPOINT = `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`;
