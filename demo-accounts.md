# Ten customers to demo with

**All of this is fake.** The 100 customers in `bank/demo_bank.sqlite` were made up by `bank/generate.py`. No real person,
account or transaction was used. The fake ones are easy to spot: CNICs start with 00000, phone numbers run from
03000000001 to 03000000100, and the bank code in every IBAN is `DEMO`.

| Caller number | PIN | Customer | What it shows |
|---|---|---|---|
| 03000000001 | 4821 | Ayesha Khan, Karachi | Everyday salary account, Rs 1,84,250. Start here. |
| 03000000002 | 7305 | Bilal Ahmed, Lahore | Ordinary current account, Rs 52,900 |
| 03000000003 | 1968 | Hamza Qureshi, Rawalpindi | Low balance, Rs 9,475, in an Asaan account |
| 03000000004 | 6240 | Zainab Malik, Islamabad | High balance, Rs 1,28,47,300, so the voice says "one crore" |
| 03000000005 | 3517 | Kamran Siddiqui, Karachi | Debit card is already blocked |
| 03000000006 | 5182 | Mehwish Raza, Lahore | Two accounts, so the balance reply gives both |
| 03000000007 | 2746 | Imran Chaudhry, Lahore | Car loan. The installment shows in the recent transactions |
| 03000000008 | 8093 | Nadia Sheikh, Kasur | Dormant account. The agent says to visit a branch |
| 03000000009 | 6471 | Faisal Mirza, Islamabad | Money coming in by Raast and IBFT |
| 03000000010 | 9356 | Rabia Hussain, Karachi | Online shopper (Daraz, Foodpanda) who also has a credit card |

To show the lockout, enter a wrong PIN three times on any number. A restart unlocks it.

Use one from the command line with `python cli.py 03000000006`.

Loan details and credit card limits are in the data, but the agent can't answer questions about them yet. It handles
balance, recent transactions and blocking a debit card.
