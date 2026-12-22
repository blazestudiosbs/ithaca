// OpenCode summarises a long session on the model that session is using. This switches Qwen's thinking off for those
// requests only: it could spend the whole output budget thinking and never write the summary ("Compaction summary
// reached the output token limit"). llama-server takes chat_template_kwargs per request.
export default {
  id: "ithaca.own-mac-summaries",
  setup: async (ctx) => {
    await ctx.session.hook("http.request", async (event) => {
      if (event.kind !== "compaction" || event.model.id !== "home") return
      const body = await event.request.clone().json()
      body.chat_template_kwargs = { ...body.chat_template_kwargs, enable_thinking: false }
      event.request = new Request(event.request, { body: JSON.stringify(body) })
    })
  },
}
