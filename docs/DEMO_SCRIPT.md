# Two minute local demo

1. Run `uv run python -m skyline.launch` after syncing dependencies.
2. Open port 8501 and choose Property search. Select Dubai Marina, rent, two
   bedrooms and a maximum budget of 150000 AED. Press Search.
3. In Advisor, type “Find a two bedroom apartment in JVC for rent”.
4. Type “Tell me about the second one”. Then type “What is Ejari?”
5. Type “Book a viewing”. Enter a future date and time in the form
   `YYYY-MM-DD 10:00`, then a fictional name and a test phone number such as
   `+971500000000`. Confirm with “yes”.
6. Type “Send SMS”, enter the test number and confirm. In mock mode the
   application records a simulated send without delivering a message.
7. Request a human advisor, then open Operations to show the transcript,
   source and timing records. End the conversation.

For a real phone demonstration, set `PUBLIC_HOST` to a public address that
forwards to port 8000, set `TWILIO_PHONE_NUMBER`, and point the Twilio number
at `POST /voice/incoming`.
