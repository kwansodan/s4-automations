export default {
  async email(message, env, ctx) {
    const webhookUrl =
      env.S4_WEBHOOK_URL || "https://aut.service4gh.com/api/v1/agents/webhooks/email/raw";
    const rawBuffer = await new Response(message.raw).arrayBuffer();

    const headers = {
      "Content-Type": "message/rfc822",
      "X-Envelope-From": message.from || "",
      "X-Envelope-To": message.to || "",
    };
    if (env.WEBHOOK_SECRET) {
      headers["X-S4-Webhook-Secret"] = env.WEBHOOK_SECRET;
    }

    const resp = await fetch(webhookUrl, {
      method: "POST",
      headers,
      body: rawBuffer,
    });

    const respText = await resp.text();
    console.log(
      JSON.stringify({
        event: "s4_inbound_email_forward",
        from: message.from,
        to: message.to,
        status: resp.status,
        body: respText.slice(0, 500),
      })
    );

    if (!resp.ok) {
      message.setReject(`Upstream webhook rejected email with HTTP ${resp.status}`);
    }
  },
};
