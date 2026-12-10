"""Generate data.cypher: SYNTHETIC closed complaint histories for the complaints graph.

    python generate_data.py            # writes data.cypher
    python generate_data.py --seed 7   # different random data, same patterns

Each complaint is generated from a "scenario": a root cause in the context of a
product, complaint reason and procedure, with its own evidence, narratives,
outcomes, date window and geography. Chains link scenarios through one customer.
"""

import argparse
import json
import random
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

OUT = Path(__file__).resolve().parent / "data.cypher"
BATCH = 100

# ---------------------------------------------------------------- reference data

PRODUCTS = [
    "Everyday Checking", "Prime Checking", "Clear Access Banking",
    "Way2Save Savings", "Platinum Savings",
    "Active Cash Card", "Autograph Card", "Reflect Card",
    "Fixed-Rate Mortgage", "FHA Loan", "VA Loan",
    "Auto Loan", "Zelle",
]

UNAUTH = "Transaction was not authorized"
CC_UNAUTH = "Card was charged for something you did not purchase with the card"
SCAM = "Fraud or scam"
OD = "Overdrafts and overdraft fees"
OPEN = "Account opened without my consent or knowledge"
CARD_OPEN = "Card opened without my consent or knowledge"
ESCROW = "Trouble during payment process"
MOD = "Struggling to pay mortgage"
ADDON = "Problems with additional add-on products or services"
CR_STATUS = "Account status incorrect"
CR_INQ = "Credit inquiries on your report that you don't recognize"
REASONS = [UNAUTH, CC_UNAUTH, SCAM, OD, OPEN, CARD_OPEN, ESCROW, MOD, ADDON, CR_STATUS, CR_INQ]

PROCEDURES = [
    ("PROC_REG_E_DISPUTE", "Regulation E electronic transfer dispute",
     "Transfers the customer did not authorize: debit card, ATM, online banking and Zelle payments sent by someone else. Provisional credit by day 10, decision by day 45."),
    ("PROC_P2P_SCAM_REVIEW", "Zelle scam claim review",
     "Payments the customer sent but was tricked into. Confirm the payment was authorized, check for bank impersonation, apply the impersonation scam reimbursement rules and report the recipient to Zelle."),
    ("PROC_REG_Z_DISPUTE", "Regulation Z credit card billing dispute",
     "Unauthorized or disputed credit card charges. No interest on the disputed amount, acknowledge in 30 days, resolve within two billing cycles."),
    ("PROC_FEE_REVIEW", "Deposit account fee review",
     "Check overdraft and account fees against disclosures, posting order and the customer's Regulation E overdraft opt-in election."),
    ("PROC_UNAUTH_ACCOUNT_REVIEW", "Unauthorized account or card opening review",
     "Verify consent for each deposit account or credit card, review the opening employee's activity, close the product, refund fees and correct credit reports."),
    ("PROC_ESCROW_REVIEW", "Mortgage escrow error review",
     "Regulation X escrow error resolution: re-run the escrow analysis against current tax and insurance bills and check disbursements."),
    ("PROC_LOSS_MIT_REVIEW", "Mortgage loss mitigation review",
     "Regulation X loss mitigation review, following FHA, VA or investor rules for the loan: re-underwrite the decision and pause foreclosure while under review."),
    ("PROC_CPI_REVIEW", "Auto collateral protection insurance review",
     "Match the borrower's own insurance to the auto loan and remove force-placed coverage, its premiums and related late fees."),
    ("PROC_FCRA_DISPUTE", "FCRA consumer reporting dispute",
     "Investigate disputed data furnished to credit bureaus or ChexSystems within 30 days and send corrections to every agency."),
]

ROOT_CAUSES = [
    ("RC_CARD_SKIMMING", "Card data captured by a skimming device", "Fraud"),
    ("RC_MERCHANT_DATA_BREACH", "Card number exposed in a merchant data breach", "Fraud"),
    ("RC_ACCOUNT_TAKEOVER", "Online banking credentials compromised", "Fraud"),
    ("RC_IMPERSONATION_SCAM", "Customer tricked by a bank impersonator", "Fraud"),
    ("RC_PURCHASE_SCAM", "Customer paid a fake seller", "Fraud"),
    ("RC_KNOWN_PARTY_USE", "Transaction made by someone the customer knew", "No bank error"),
    ("RC_POSTING_ORDER", "Transactions posted largest-first, multiplying overdrafts", "Process"),
    ("RC_OPTOUT_DEFECT", "Overdraft fee charged despite opt-out", "System"),
    ("RC_SALES_INCENTIVE", "Employee opened product to meet sales goals", "Employee misconduct"),
    ("RC_ESCROW_UPDATE_MISSED", "New tax or insurance bill not applied to escrow", "Process"),
    ("RC_MOD_CALC_ERROR", "Loan modification eligibility calculated incorrectly", "System"),
    ("RC_PAYMENT_MISAPPLIED", "Payment posted to suspense or the wrong account", "Process"),
    ("RC_CPI_DUPLICATE", "Insurance force-placed although borrower had coverage", "Vendor"),
    ("RC_FURNISHER_ERROR", "Wrong account status sent to credit bureaus or ChexSystems", "Data"),
    ("RC_CUSTOMER_MISUNDERSTANDING", "Bank acted correctly, terms not understood", "No bank error"),
]

# state: (weight, ZIP3 prefixes)
STATES = {
    "CA": (22, ["900", "902", "913", "917", "921", "926", "935", "941", "945", "950", "958"]),
    "TX": (12, ["750", "752", "761", "770", "773", "782", "786", "787"]),
    "FL": (10, ["322", "327", "328", "331", "334", "336"]),
    "AZ": (5, ["850", "852", "853", "857"]),
    "NY": (5, ["100", "104", "112", "117"]),
    "NC": (5, ["275", "277", "282"]),
    "GA": (5, ["300", "303", "306", "310"]),
    "NJ": (5, ["070", "076", "077", "088"]),
    "PA": (4, ["150", "191", "194"]),
    "VA": (4, ["220", "222", "232"]),
    "CO": (3, ["800", "802", "809"]),
    "WA": (3, ["980", "981", "984"]),
    "NV": (3, ["889", "891", "895"]),
    "MN": (3, ["553", "554", "559"]),
    "IL": (3, ["601", "604", "606"]),
    "MD": (3, ["208", "210", "212"]),
    "OR": (2, ["970", "972", "974"]),
    "UT": (2, ["840", "841", "844"]),
    "SC": (2, ["290", "294", "296"]),
    "OH": (2, ["432", "441", "452"]),
}

CITIES = ["Miami", "Houston", "Atlanta", "Las Vegas", "Phoenix", "Chicago", "Orlando",
          "Dallas", "Los Angeles", "Newark", "San Antonio", "Tampa"]
TERMINALS = ["gas pump", "convenience store card reader", "ATM", "parking garage pay station",
             "restaurant card terminal"]
ITEMS = ["electronics", "airline tickets", "gift cards", "designer clothing", "a hotel stay",
         "concert tickets"]
SCAM_ITEMS = ["a puppy", "concert tickets", "a used car deposit", "an apartment deposit",
              "a gaming console", "furniture"]

ALL = (date(2023, 1, 1), date(2026, 10, 31))
EARLY_SALES = (date(2023, 1, 1), date(2024, 6, 30))
SKIM_WAVE = (date(2024, 5, 1), date(2024, 9, 30))
POSTING_ERA = (date(2023, 1, 1), date(2024, 6, 30))       # posting order changed mid-2024
OPTOUT_DEFECT = (date(2025, 1, 6), date(2025, 6, 30))     # account system migration
MOD_DEFECT = (date(2023, 1, 1), date(2024, 10, 15))       # decision tool fixed Oct 2024
CPI_VENDOR = (date(2023, 1, 1), date(2024, 12, 31))       # old insurance tracking vendor
SCAM_RISE = (date(2024, 7, 1), date(2026, 10, 31))
TAKEOVER_RISE = (date(2025, 1, 1), date(2026, 10, 31))
INSURANCE_SPIKE = (date(2025, 9, 1), date(2026, 2, 28))   # homeowners premium renewals

CHECKING = {"Everyday Checking": 70, "Prime Checking": 15, "Clear Access Banking": 15}
CARDS = {"Active Cash Card": 45, "Autograph Card": 30, "Reflect Card": 25}
MORTGAGES = {"Fixed-Rate Mortgage": 65, "FHA Loan": 25, "VA Loan": 10}

M, N, E = "Closed with monetary relief", "Closed with non-monetary relief", "Closed with explanation"

# ---------------------------------------------------------------- scenarios
# count     standalone complaints to generate (0 = only used in chains)
# products  {name: weight}
# dates     [(start, end, weight)]
# hot       (states, share): share of customers drawn from these states
# amt       (low, high) money amount used in text and refunds
# ev        [type, description, root cause or None]; one per root cause is always
#           kept, the rest are optional extras
# res       [(weight, type, amount: "amt" | "refund" | "fees" | number | (lo, hi), description)]

S = {}

S["skim_debit"] = dict(
    count=34, reason=UNAUTH, products=CHECKING, proc="PROC_REG_E_DISPUTE", rc=["RC_CARD_SKIMMING"],
    dates=[(*ALL, 1), (*SKIM_WAVE, 1)], hot=(["FL", "TX", "AZ"], 0.5), amt=(150, 2500), days=(10, 40),
    txt=["{n} debit card purchases in {city} that I never made. My card was in my wallet at home the whole time.",
         "ATM withdrawals totaling ${amt} at a location I have never been to. I still have my card.",
         "My debit card was used at stores in {city} on a day I was at work with the card."],
    ev=[["Card transaction authorization log", "Purchases made with the magnetic stripe, not the chip", "RC_CARD_SKIMMING"],
        ["Merchant terminal compromise report", "Card used days earlier at a {terminal} later found to have a skimmer", "RC_CARD_SKIMMING"],
        ["ATM surveillance image", "Person at the ATM is not the customer", None]],
    res=[(1, M, "amt", "Disputed transactions refunded and card reissued")])

S["breach_debit"] = dict(
    count=24, reason=UNAUTH, products=CHECKING, proc="PROC_REG_E_DISPUTE", rc=["RC_MERCHANT_DATA_BREACH"],
    dates=[(*ALL, 1)], amt=(20, 900), days=(10, 35),
    txt=["Online charges on my debit card from websites I have never used.",
         "Small recurring charges on my checking account from a merchant I don't recognize, ${amt} so far.",
         "Someone used my debit card number online right after a store I shop at announced a data breach."],
    ev=[["Card transaction authorization log", "Card-not-present charges at merchants the customer never used", "RC_MERCHANT_DATA_BREACH"],
        ["Merchant breach notification", "Card number listed in a retailer's breach notification", "RC_MERCHANT_DATA_BREACH"]],
    res=[(1, M, "amt", "Charges refunded and card reissued")])

S["takeover_debit"] = dict(
    count=22, reason=UNAUTH, products={"Everyday Checking": 75, "Prime Checking": 25},
    proc="PROC_REG_E_DISPUTE", rc=["RC_ACCOUNT_TAKEOVER"],
    dates=[(*ALL, 1), (*TAKEOVER_RISE, 1.5)], amt=(500, 6000), days=(10, 30),
    txt=["Someone got into my online banking and transferred ${amt} out of my checking account.",
         "My password was changed, a new bill pay payee was added and ${amt} is gone.",
         "I got an alert that my email was changed, then ${amt} was moved out of my account."],
    ev=[["Online banking login log", "Login from a new device and unfamiliar IP address before the transfers", "RC_ACCOUNT_TAKEOVER"],
        ["Device fingerprint record", "Device never linked to the customer before", "RC_ACCOUNT_TAKEOVER"],
        ["Online bill pay audit log", "New payee added minutes after a password reset", "RC_ACCOUNT_TAKEOVER"]],
    res=[(1, M, "amt", "Transfers reversed, credentials reset and two-factor authentication turned on")])

S["known_debit"] = dict(
    count=14, reason=UNAUTH, products=CHECKING, proc="PROC_REG_E_DISPUTE", rc=["RC_KNOWN_PARTY_USE"],
    dates=[(*ALL, 1)], amt=(40, 800), days=(15, 45), disputed=0.4,
    txt=["There are debit card charges on my account that I did not make.",
         "I see ${amt} in purchases on my checking account that I don't recognize.",
         "Charges at stores near my home that I never made."],
    ev=[["Card transaction authorization log", "Chip and PIN used on the customer's own card", "RC_KNOWN_PARTY_USE"],
        ["Customer call recording", "Customer confirmed a family member had access to the card and PIN", "RC_KNOWN_PARTY_USE"]],
    res=[(1, E, 0, "Transactions made with the customer's card and PIN by someone with access to it")])

S["skim_cc"] = dict(
    count=16, reason=CC_UNAUTH, products=CARDS, proc="PROC_REG_Z_DISPUTE", rc=["RC_CARD_SKIMMING"],
    dates=[(*ALL, 1), (*SKIM_WAVE, 1)], hot=(["FL", "TX", "AZ"], 0.5), amt=(200, 3500), days=(20, 55),
    txt=["My {card} was charged in {city} for {item} on a day I was home with the card.",
         "Charges at gas stations and stores in {city} on my credit card that I did not make.",
         "{n} in-store charges on my credit card in a city I wasn't in."],
    ev=[["Card transaction authorization log", "Counterfeit card used with copied magnetic stripe data", "RC_CARD_SKIMMING"],
        ["Merchant terminal compromise report", "Card used days earlier at a {terminal} later found to have a skimmer", "RC_CARD_SKIMMING"]],
    res=[(1, M, "amt", "Charges credited and card reissued")])

S["breach_cc"] = dict(
    count=24, reason=CC_UNAUTH, products=CARDS, proc="PROC_REG_Z_DISPUTE", rc=["RC_MERCHANT_DATA_BREACH"],
    dates=[(*ALL, 1)], amt=(30, 2500), days=(20, 60), disputed=0.1,
    txt=["Charges on my {card} for {item} I never bought.",
         "My credit card was charged every month by a merchant I've never heard of.",
         "Online charges on my {card} totaling ${amt}. The first dispute was denied without explanation."],
    ev=[["Card transaction authorization log", "Card-not-present charges from merchants the customer never used", "RC_MERCHANT_DATA_BREACH"],
        ["Merchant breach notification", "Card number found in a published breach data set", "RC_MERCHANT_DATA_BREACH"],
        ["Merchant response", "Merchant could not show the cardholder authorized the purchase", None]],
    res=[(1, M, "amt", "Charges and related interest credited")])

S["known_cc"] = dict(
    count=8, reason=CC_UNAUTH, products=CARDS, proc="PROC_REG_Z_DISPUTE", rc=["RC_KNOWN_PARTY_USE"],
    dates=[(*ALL, 1)], amt=(50, 1200), days=(25, 60), disputed=0.4,
    txt=["Charges on my credit card that I did not make.",
         "There are ${amt} in purchases on my {card} that I don't recognize."],
    ev=[["Card transaction authorization log", "Purchases made by an authorized user on the account", "RC_KNOWN_PARTY_USE"],
        ["Merchant response", "Delivery receipt signed at the cardholder's address", "RC_KNOWN_PARTY_USE"]],
    res=[(1, E, 0, "Charges made by an authorized user on the account")])

S["imperson_zelle"] = dict(
    count=32, reason=SCAM, products={"Zelle": 1}, proc="PROC_P2P_SCAM_REVIEW", rc=["RC_IMPERSONATION_SCAM"],
    dates=[(*ALL, 1), (*SCAM_RISE, 2)], amt=(400, 6000), days=(10, 30), older=0.4, disputed=0.15,
    txt=["Someone called pretending to be Wells Fargo fraud and had me send ${amt} through Zelle to protect my money.",
         "I got a text about a suspicious charge, then a call from the bank told me to send ${amt} by Zelle to a safe account.",
         "A caller who knew my account details said my account was hacked and walked me through sending ${amt} on Zelle."],
    ev=[["Zelle payment record", "Payment sent by the customer to a newly added recipient", "RC_IMPERSONATION_SCAM"],
        ["Customer call recording", "Caller spoofed the bank's phone number", "RC_IMPERSONATION_SCAM"],
        ["Text message screenshot", "Fake fraud alert text sent before the call", "RC_IMPERSONATION_SCAM"]],
    res=[(80, M, "amt", "Reimbursed under the impersonation scam policy"),
         (20, E, 0, "Payment confirmed after a scam warning, so it is not eligible for reimbursement")])

S["purchase_zelle"] = dict(
    count=16, reason=SCAM, products={"Zelle": 1}, proc="PROC_P2P_SCAM_REVIEW", rc=["RC_PURCHASE_SCAM"],
    dates=[(*ALL, 1)], amt=(100, 2500), days=(10, 25), disputed=0.5,
    txt=["I paid ${amt} on Zelle for {scam_item} and the seller disappeared.",
         "I sent ${amt} through Zelle for {scam_item} I found online. It never existed and the bank won't help."],
    ev=[["Zelle payment record", "Recipient reported by other customers", "RC_PURCHASE_SCAM"],
        ["Online listing screenshot", "Listing removed and seller account closed", "RC_PURCHASE_SCAM"]],
    res=[(85, E, 0, "Purchase scams are not covered by the reimbursement policy. Recipient reported to Zelle"),
         (15, M, "amt", "Funds recovered from the recipient's bank")])

S["takeover_zelle"] = dict(
    count=8, reason=SCAM, products={"Zelle": 1}, proc="PROC_REG_E_DISPUTE", rc=["RC_ACCOUNT_TAKEOVER"],
    dates=[(*ALL, 1), (*TAKEOVER_RISE, 1.5)], amt=(300, 3000), days=(10, 30),
    txt=["Someone got into my account and sent ${amt} through Zelle.",
         "Zelle payments of ${amt} went to someone I don't know after my password was changed."],
    ev=[["Zelle payment record", "Payment sent from an unrecognized device", "RC_ACCOUNT_TAKEOVER"],
        ["Online banking login log", "Session from an unfamiliar IP address before the payment", "RC_ACCOUNT_TAKEOVER"]],
    res=[(1, M, "amt", "Zelle payment reimbursed as unauthorized")])

S["od_posting"] = dict(
    count=26, reason=OD, products={"Everyday Checking": 85, "Prime Checking": 15},
    proc="PROC_FEE_REVIEW", rc=["RC_POSTING_ORDER"], dates=[(*POSTING_ERA, 1)], days=(7, 20),
    txt=["I was charged {n} overdraft fees in one day because my largest payment was posted first.",
         "The bank reordered my transactions from highest to lowest and I got {n} overdraft fees.",
         "One large check cleared first and every small purchase after it overdrew. {n} fees."],
    ev=[["Account posting history", "Largest item posted first, turning one overdraft into {n}", "RC_POSTING_ORDER"],
        ["Fee assessment log", "{n} $35 fees on the same business day", None]],
    res=[(1, M, "refund", "All but one overdraft fee refunded")])

S["od_optout"] = dict(
    count=16, reason=OD, products={"Everyday Checking": 85, "Prime Checking": 15},
    proc="PROC_FEE_REVIEW", rc=["RC_OPTOUT_DEFECT"], dates=[(*OPTOUT_DEFECT, 1)], days=(7, 20),
    txt=["I opted out of overdraft coverage but I'm being charged fees on debit card purchases.",
         "Overdraft fees on card purchases even though I never opted in to overdraft coverage.",
         "{n} overdraft fees this month. I turned overdraft coverage off years ago."],
    ev=[["Overdraft opt-in record", "Opt-out not carried over in the account system migration", "RC_OPTOUT_DEFECT"],
        ["Fee assessment log", "Fees charged on one-time debit card purchases", "RC_OPTOUT_DEFECT"]],
    res=[(1, M, "fees", "All overdraft fees since the opt-out refunded")])

S["od_misunderstand"] = dict(
    count=20, reason=OD, products={"Everyday Checking": 85, "Prime Checking": 15},
    proc="PROC_FEE_REVIEW", rc=["RC_CUSTOMER_MISUNDERSTANDING"], dates=[(*ALL, 1)], days=(7, 20), disputed=0.3,
    txt=["My paycheck showed in my balance but my purchases still overdrew.",
         "I was charged overdraft fees even though I deposited money that same day.",
         "Charged {n} overdraft fees. I had money in the account, it was just pending."],
    ev=[["Account posting history", "Deposit on hold under the funds availability policy", "RC_CUSTOMER_MISUNDERSTANDING"],
        ["Account agreement", "Overdraft and funds availability terms disclosed at opening", "RC_CUSTOMER_MISUNDERSTANDING"]],
    res=[(70, E, 0, "Fees charged under the disclosed funds availability policy"),
         (30, M, 35, "One fee refunded as a courtesy")])

SALES_EV = [
    ["Account opening e-signature record", "No customer e-signature on the application", "RC_SALES_INCENTIVE"],
    ["Employee sales activity report", "Banker opened an unusually high number of products that week", "RC_SALES_INCENTIVE"],
    ["Customer signature comparison", "Signature on the application does not match the customer's", "RC_SALES_INCENTIVE"],
]

S["open_sales"] = dict(
    count=18, reason=OPEN, products={"Everyday Checking": 50, "Way2Save Savings": 35, "Platinum Savings": 15},
    proc="PROC_UNAUTH_ACCOUNT_REVIEW", rc=["RC_SALES_INCENTIVE"],
    dates=[(*EARLY_SALES, 3), (*ALL, 1)], hot=(["CA", "AZ"], 0.6), amt=(25, 300), days=(20, 45),
    txt=["I found a {product} account in my name that I never asked for.",
         "A banker opened a second account for me without asking when I came in to deposit a check.",
         "My mother has accounts she never opened. The branch says she signed for them."],
    ev=SALES_EV,
    res=[(60, M, "amt", "Account closed and all fees refunded"),
         (40, N, 0, "Account closed with no fees charged")])

S["card_sales"] = dict(
    count=14, reason=CARD_OPEN, products=CARDS, proc="PROC_UNAUTH_ACCOUNT_REVIEW", rc=["RC_SALES_INCENTIVE"],
    dates=[(*EARLY_SALES, 3), (*ALL, 1)], hot=(["CA", "AZ"], 0.6), amt=(39, 195), days=(20, 45),
    txt=["I received a {card} in the mail that I never applied for.",
         "A credit card was opened in my name when I only went to the branch to deposit a check.",
         "There's a Wells Fargo credit card on my account that I never asked for, with an annual fee."],
    ev=[["Credit application record", "Application submitted from a branch workstation without the customer present", "RC_SALES_INCENTIVE"],
        ["Employee sales activity report", "Banker submitted card applications for several existing customers that day", "RC_SALES_INCENTIVE"]],
    res=[(55, M, "amt", "Card closed and fees refunded"),
         (45, N, 0, "Card closed and removed from credit reports")])

S["open_mistake"] = dict(
    count=6, reason=OPEN, products={"Way2Save Savings": 60, "Everyday Checking": 40},
    proc="PROC_UNAUTH_ACCOUNT_REVIEW", rc=["RC_CUSTOMER_MISUNDERSTANDING"], dates=[(*ALL, 1)], days=(15, 30),
    txt=["There is a savings account in my name I don't remember opening.",
         "I see an account I never opened linked to my online banking."],
    ev=[["Account opening e-signature record", "Customer's e-signature and ID verified at opening", "RC_CUSTOMER_MISUNDERSTANDING"]],
    res=[(1, E, 0, "Account was opened by the customer as part of a checking and savings bundle")])

S["escrow_missed"] = dict(
    count=24, reason=ESCROW, products=MORTGAGES, proc="PROC_ESCROW_REVIEW", rc=["RC_ESCROW_UPDATE_MISSED"],
    dates=[(*ALL, 1), (*INSURANCE_SPIKE, 0.6)], amt=(200, 3500), days=(15, 45),
    txt=["My mortgage payment went up because of an escrow shortage, but my property taxes went down.",
         "I changed homeowners insurance and the bank paid both the old and new policies from escrow.",
         "The bank didn't pay my property tax from escrow and the county added a penalty.",
         "My escrow shows a shortage after I sent proof that I paid the tax bill myself."],
    ev=[["Escrow analysis statement", "Analysis used an outdated tax or insurance amount", "RC_ESCROW_UPDATE_MISSED"],
        ["County tax bill", "Current bill differs from the escrow projection", "RC_ESCROW_UPDATE_MISSED"],
        ["Homeowners insurance declaration page", "New policy sent to the bank before renewal", "RC_ESCROW_UPDATE_MISSED"],
        ["Escrow disbursement record", "Disbursement missing or paid to the wrong insurer", "RC_ESCROW_UPDATE_MISSED"]],
    res=[(55, N, 0, "Escrow re-analyzed and monthly payment corrected"),
         (45, M, "amt", "Penalty or duplicate premium reimbursed and escrow corrected")])

S["escrow_misund"] = dict(
    count=14, reason=ESCROW, products=MORTGAGES, proc="PROC_ESCROW_REVIEW", rc=["RC_CUSTOMER_MISUNDERSTANDING"],
    dates=[(*ALL, 1), (*INSURANCE_SPIKE, 1)], days=(10, 30), disputed=0.2,
    txt=["My monthly payment went up again after the escrow analysis. I want a breakdown.",
         "My escrow shortage notice says I owe money and I don't understand why.",
         "Why did my mortgage payment increase when my interest rate is fixed?"],
    ev=[["Escrow analysis statement", "Increase matches a higher insurance premium or tax reassessment", "RC_CUSTOMER_MISUNDERSTANDING"],
        ["County tax bill", "New assessed value raised the annual tax bill", "RC_CUSTOMER_MISUNDERSTANDING"]],
    res=[(1, E, 0, "Escrow breakdown sent and shortage spread over 12 months")])

S["escrow_misapplied"] = dict(
    count=6, reason=ESCROW, products=MORTGAGES, proc="PROC_ESCROW_REVIEW", rc=["RC_PAYMENT_MISAPPLIED"],
    dates=[(*ALL, 1)], days=(15, 40),
    txt=["My mortgage payment was taken from my account but the bank says I didn't pay.",
         "I made my full payment and it went into a suspense account instead of my loan."],
    ev=[["Payment history report", "Payment received on time but posted to suspense", "RC_PAYMENT_MISAPPLIED"]],
    res=[(1, N, 0, "Payment applied to the loan and late fee reversed")])

S["mod_calc"] = dict(
    count=16, reason=MOD, products=MORTGAGES, proc="PROC_LOSS_MIT_REVIEW", rc=["RC_MOD_CALC_ERROR"],
    dates=[(*MOD_DEFECT, 1)], amt=(2000, 25000), days=(30, 75), late=0.25, disputed=0.3,
    txt=["My loan modification was denied even though my income clearly qualifies.",
         "I was denied a modification and then the bank started foreclosure while I was appealing.",
         "The bank says I don't qualify for a modification but won't show me the calculation."],
    ev=[["Loan modification decision worksheet", "Fees counted twice in the eligibility calculation", "RC_MOD_CALC_ERROR"],
        ["Underwriting system audit log", "Error matches a known defect in the decision tool", "RC_MOD_CALC_ERROR"],
        ["Foreclosure referral record", "Foreclosure referral sent while the review was pending", None]],
    res=[(60, N, 0, "Modification re-reviewed and approved"),
         (40, M, "amt", "Foreclosure stopped, modification approved and remediation paid")])

S["mod_trial"] = dict(
    count=8, reason=MOD, products=MORTGAGES, proc="PROC_LOSS_MIT_REVIEW", rc=["RC_PAYMENT_MISAPPLIED"],
    dates=[(*ALL, 1)], days=(25, 50),
    txt=["My trial payment plan was cancelled even though I made every payment on time.",
         "The bank says I missed a trial payment that I have a receipt for."],
    ev=[["Payment history report", "Trial payments placed in suspense and not counted", "RC_PAYMENT_MISAPPLIED"]],
    res=[(1, N, 0, "Trial plan reinstated and payments applied")])

S["mod_denied_ok"] = dict(
    count=10, reason=MOD, products=MORTGAGES, proc="PROC_LOSS_MIT_REVIEW", rc=["RC_CUSTOMER_MISUNDERSTANDING"],
    dates=[(*ALL, 1)], days=(30, 60), disputed=0.4,
    txt=["I was denied for a loan modification and I don't think it's fair.",
         "The bank won't lower my mortgage payment even though I lost hours at work."],
    ev=[["Loan modification decision worksheet", "Income above the program's affordability limit, calculated correctly", "RC_CUSTOMER_MISUNDERSTANDING"]],
    res=[(1, E, 0, "Denial upheld and other options explained")])

S["cpi_dup"] = dict(
    count=22, reason=ADDON, products={"Auto Loan": 1}, proc="PROC_CPI_REVIEW", rc=["RC_CPI_DUPLICATE"],
    dates=[(*CPI_VENDOR, 4), (*ALL, 1)], amt=(400, 2400), days=(20, 50), late=0.1,
    txt=["Wells Fargo added car insurance to my auto loan even though I already had full coverage.",
         "I was charged for insurance on my car loan for months. I had my own policy the whole time.",
         "They added collateral insurance even though I sent my insurance card twice."],
    ev=[["Insurance tracking vendor record", "Vendor failed to match the customer's policy to the loan", "RC_CPI_DUPLICATE"],
        ["Borrower proof of insurance", "Continuous coverage since the loan started", "RC_CPI_DUPLICATE"],
        ["Payment history report", "Late fees began the month the premium was added", None]],
    res=[(1, M, "amt", "Insurance removed and premiums refunded")])

S["cpi_lapse"] = dict(
    count=8, reason=ADDON, products={"Auto Loan": 1}, proc="PROC_CPI_REVIEW", rc=["RC_CUSTOMER_MISUNDERSTANDING"],
    dates=[(*ALL, 1)], days=(15, 35), disputed=0.3,
    txt=["I was charged for force-placed insurance while I was changing insurers.",
         "Insurance was added to my car loan and I don't think I should pay for it."],
    ev=[["Borrower proof of insurance", "Policy lapsed between insurers", "RC_CUSTOMER_MISUNDERSTANDING"]],
    res=[(1, E, 0, "Insurance was charged only for the actual lapse in coverage")])

S["cr_furnisher"] = dict(
    count=16, reason=CR_STATUS,
    products={"Active Cash Card": 20, "Autograph Card": 10, "Reflect Card": 15, "Fixed-Rate Mortgage": 20,
              "Way2Save Savings": 10, "Everyday Checking": 10, "Auto Loan": 15},
    proc="PROC_FCRA_DISPUTE", rc=["RC_FURNISHER_ERROR"], dates=[(*ALL, 1)], days=(15, 30),
    txt=["My {product} is paid off and closed but still shows a balance on my credit report.",
         "A late payment was reported on my {product} the month I enrolled in a hardship program.",
         "My closed {product} was reported as closed for an unpaid balance and now I can't open an account elsewhere."],
    ev=[["Credit bureau dispute record", "Reported status does not match the account record", "RC_FURNISHER_ERROR"],
        ["Payment history report", "Account record shows the correct status", "RC_FURNISHER_ERROR"]],
    res=[(1, N, 0, "Reported status corrected with every agency")])

S["cr_accurate"] = dict(
    count=6, reason=CR_STATUS, products={"Active Cash Card": 40, "Auto Loan": 30, "Fixed-Rate Mortgage": 30},
    proc="PROC_FCRA_DISPUTE", rc=["RC_CUSTOMER_MISUNDERSTANDING"], dates=[(*ALL, 1)], days=(15, 30), disputed=0.4,
    txt=["Wells Fargo reported a late payment on my {product} and I want it removed.",
         "My {product} shows a late payment that is hurting my credit score."],
    ev=[["Payment history report", "Payment was received after the grace period", "RC_CUSTOMER_MISUNDERSTANDING"]],
    res=[(1, E, 0, "Late payment was reported accurately")])

# ---- chain-only scenarios: the follow-up complaint in a chain

S["od_sales"] = dict(
    count=0, reason=OD, products={"Everyday Checking": 1}, proc="PROC_UNAUTH_ACCOUNT_REVIEW", rc=["RC_SALES_INCENTIVE"],
    amt=(70, 400), days=(20, 45),
    txt=["I'm being charged overdraft and monthly fees on a checking account I never opened.",
         "Fees are piling up on an account a banker opened without asking me."],
    ev=[SALES_EV[0], ["Fee assessment log", "Fees on an account with no customer activity", None]],
    res=[(1, M, "amt", "Account closed and all fees refunded")])

S["cr_inq_sales"] = dict(
    count=0, reason=CR_INQ, products=CARDS, proc="PROC_FCRA_DISPUTE", rc=["RC_SALES_INCENTIVE"], days=(15, 30),
    txt=["A hard inquiry from Wells Fargo is on my credit report for a card I never applied for.",
         "My credit score dropped because of an inquiry for a credit card I didn't ask for."],
    ev=[["Credit bureau inquiry record", "Inquiry from an application submitted without the customer's consent", "RC_SALES_INCENTIVE"]],
    res=[(1, N, 0, "Inquiry removed from credit reports")])

S["cr_cpi"] = dict(
    count=0, reason=CR_STATUS, products={"Auto Loan": 1}, proc="PROC_FCRA_DISPUTE",
    rc=["RC_CPI_DUPLICATE", "RC_FURNISHER_ERROR"], days=(15, 30),
    txt=["My auto loan shows late payments that only happened because insurance was added to my loan.",
         "Late payments on my car loan are on my credit report because of insurance I didn't need."],
    ev=[["Payment history report", "Late payments caused by the insurance premium added to the installment", "RC_CPI_DUPLICATE"],
        ["Credit bureau dispute record", "Late statuses reported for those months", "RC_FURNISHER_ERROR"]],
    res=[(1, N, 0, "Late payments removed from credit reports")])

S["cr_misapplied"] = dict(
    count=0, reason=CR_STATUS, products={"Fixed-Rate Mortgage": 70, "FHA Loan": 30}, proc="PROC_FCRA_DISPUTE",
    rc=["RC_PAYMENT_MISAPPLIED", "RC_FURNISHER_ERROR"], days=(15, 30),
    txt=["Wells Fargo reported my mortgage 30 days late even though my payment came out on time.",
         "My credit report shows a late mortgage payment for a month the bank lost my payment."],
    ev=[["Payment history report", "Payment received on time but posted to suspense", "RC_PAYMENT_MISAPPLIED"],
        ["Credit bureau dispute record", "Late status reported for a month that was paid on time", "RC_FURNISHER_ERROR"]],
    res=[(1, N, 0, "Late payment removed from all credit reports")])

S["mod_escrow"] = dict(
    count=0, reason=MOD, products=MORTGAGES, proc="PROC_LOSS_MIT_REVIEW", rc=["RC_ESCROW_UPDATE_MISSED"],
    days=(30, 60),
    txt=["After my escrow payment jumped I fell behind and applied for help, but my modification was denied.",
         "The escrow increase made my payment unaffordable and the bank denied my request for assistance."],
    ev=[["Escrow analysis statement", "Affordability test used the inflated escrow amount", "RC_ESCROW_UPDATE_MISSED"],
        ["Loan modification decision worksheet", "Denial driven by the escrow portion of the payment", "RC_ESCROW_UPDATE_MISSED"]],
    res=[(1, N, 0, "Escrow corrected and modification approved")])

# ---- chains: one customer, scenarios in order, (min, max) days between complaints
CHAINS = [
    # (count, [scenarios], gap days, notes)
    (6, ["open_sales", "od_sales", "cr_inq_sales"], (10, 60)),
    (6, ["card_sales", "cr_inq_sales"], (10, 60)),
    (8, ["cpi_dup", "cr_cpi"], (20, 90)),
    (8, ["escrow_missed", "mod_escrow"], (30, 150)),
    (6, ["escrow_misapplied", "cr_misapplied"], (10, 60)),
    (8, ["takeover_debit", "takeover_zelle"], (0, 3)),
]
SAME_PRODUCT = {("cpi_dup", "cr_cpi"), ("escrow_missed", "mod_escrow"), ("escrow_misapplied", "cr_misapplied")}

# ---------------------------------------------------------------- generation


def pick(weights):
    return random.choices(list(weights), weights=list(weights.values()))[0]


def rand_date(start, end):
    return start + timedelta(days=random.randint(0, (end - start).days))


class Generator:
    def __init__(self):
        self.customers = []
        self.complaints = []

    def new_customer(self, sc, product):
        hot = sc.get("hot")
        if hot and random.random() < hot[1]:
            state = random.choice(hot[0])
        else:
            state = pick({s: w for s, (w, _) in STATES.items()})
        tags = []
        if random.random() < sc.get("older", 0.15):
            tags.append("Older American")
        if random.random() < (0.7 if product == "VA Loan" else 0.04):
            tags.append("Servicemember")
        cid = f"CUST-{len(self.customers) + 1:05d}"
        self.customers.append({"id": cid, "state": state,
                               "zip": random.choice(STATES[state][1]) + "XX", "tags": tags})
        return cid

    def complaint(self, key, cust=None, when=None, product=None):
        sc = S[key]
        product = product or pick(sc["products"])
        if when is None:
            windows = sc.get("dates", [(*ALL, 1)])
            start, end, _ = random.choices(windows, weights=[w for *_, w in windows])[0]
            when = rand_date(start, end)
        when = min(when, ALL[1])
        if cust is None:
            if self.complaints and random.random() < 0.04:   # occasional unrelated repeat customer
                cust = random.choice(self.complaints)["cust"]
            else:
                cust = self.new_customer(sc, product)

        lo, hi = sc.get("amt", (100, 1000))
        n = random.randint(2, 6)
        slots = {"amt": f"{round(random.uniform(lo, hi), 2):,.2f}", "n": n,
                 "city": random.choice(CITIES), "terminal": random.choice(TERMINALS),
                 "item": random.choice(ITEMS), "scam_item": random.choice(SCAM_ITEMS),
                 "card": product, "product": product}
        amount = float(slots["amt"].replace(",", ""))

        # evidence: one per root cause always, then optional extras, at most 3
        required, extras = [], []
        for item in sc["ev"]:
            (required if item[2] and item[2] not in {r[2] for r in required} else extras).append(item)
        evidence = required + random.sample(extras, k=random.randint(0, max(0, min(len(extras), 3 - len(required)))))
        evidence = [[t, d.format(**slots), rc] for t, d, rc in evidence]
        assert all(rc is None or rc in sc["rc"] for _, _, rc in evidence), key

        rtype, ramount, rdesc = random.choices([r[1:] for r in sc["res"]], weights=[r[0] for r in sc["res"]])[0]
        relief = {"amt": amount, "refund": (n - 1) * 35.0, "fees": n * 35.0}.get(ramount, ramount)

        self.complaints.append({
            "scenario": key, "cust": cust, "date": when, "prod": product, "rsn": sc["reason"],
            "txt": random.choice(sc["txt"]).format(**slots), "proc": sc["proc"],
            "days": random.randint(*sc["days"]), "rc": sc["rc"], "ev": evidence,
            "res": [rtype, float(relief), rdesc],
            "late": random.random() < sc.get("late", 0.05),
            "disputed": random.random() < sc.get("disputed", 0.05),
        })
        return self.complaints[-1]

    def run(self):
        for key, sc in S.items():
            for _ in range(sc["count"]):
                self.complaint(key)
        for count, steps, gap in CHAINS:
            for _ in range(count):
                first = self.complaint(steps[0])
                prev = first
                for step in steps[1:]:
                    same = (steps[0], step) in SAME_PRODUCT
                    prev = self.complaint(step, cust=first["cust"],
                                          when=prev["date"] + timedelta(days=random.randint(*gap)),
                                          product=first["prod"] if same else None)
        self.complaints.sort(key=lambda c: (c["date"], c["cust"]))
        for i, c in enumerate(self.complaints, start=1):
            c["id"] = f"C-{100000 + i}"


# ---------------------------------------------------------------- Cypher output


def cy(v):
    """Python value -> Cypher literal."""
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, str):
        assert ";" not in v, v
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, date):
        return json.dumps(v.isoformat())
    if isinstance(v, list):
        return "[" + ", ".join(cy(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{" + ", ".join(f"{k}: {cy(x)}" for k, x in v.items()) + "}"
    raise TypeError(v)


LOAD_COMPLAINTS = """
MATCH (cu:Customer {customerId: c.cust})
MATCH (prod:Product {name: c.prod})
MATCH (rsn:Reason {name: c.rsn})
MATCH (proc:Procedure {code: c.proc})
MERGE (cmp:Complaint {complaintId: c.id})
SET cmp.dateReceived = date(c.date),
    cmp.channel = c.ch,
    cmp.narrative = c.txt,
    cmp.status = "Closed",
    cmp.timelyResponse = NOT c.late,
    cmp.consumerDisputed = c.disputed
MERGE (cu)-[:FILED]->(cmp)
MERGE (cmp)-[:ABOUT]->(prod)
MERGE (cmp)-[:HAS_REASON]->(rsn)
MERGE (inv:Investigation {investigationId: c.id + "-INV"})
SET inv.openedDate = date(c.date) + duration({days: 1}),
    inv.closedDate = date(c.date) + duration({days: c.days}),
    inv.status = "Closed"
MERGE (cmp)-[:HAS_INVESTIGATION]->(inv)
MERGE (inv)-[:FOLLOWED]->(proc)
MERGE (res:Resolution {resolutionId: c.id + "-RES"})
SET res.type = c.res[0],
    res.monetaryRelief = c.res[1],
    res.description = c.res[2],
    res.date = date(c.date) + duration({days: c.days})
MERGE (cmp)-[:HAS_RESOLUTION]->(res)
WITH cmp, inv, c
CALL (cmp, c) {
  UNWIND c.rc AS rcCode
  MATCH (rc:RootCause {code: rcCode})
  MERGE (cmp)-[:HAS_ROOT_CAUSE]->(rc)
}
CALL (inv, c) {
  UNWIND range(0, size(c.ev) - 1) AS i
  WITH inv, c, i, c.ev[i] AS ev
  MERGE (e:Evidence {evidenceId: c.id + "-E" + toString(i + 1)})
  SET e.type = ev[0],
      e.description = ev[1],
      e.date = date(c.date) + duration({days: 2 + 3 * i})
  MERGE (inv)-[:COLLECTED]->(e)
  WITH e, ev
  UNWIND CASE WHEN ev[2] IS NULL THEN [] ELSE [ev[2]] END AS rcCode
  MATCH (rc:RootCause {code: rcCode})
  MERGE (e)-[:SUPPORTS]->(rc)
}
RETURN count(*) AS complaintsLoaded;
"""


def write(gen, seed):
    channels = {"Web": 70, "Phone": 15, "Referral": 8, "Postal mail": 5, "Email": 2}
    out = []
    out.append(f"""// ===================================================================
// Complaints graph: data. SYNTHETIC training data, not real complaints.
// Generated by generate_data.py (seed {seed}). Edit the generator, not this file.
// Run schema.cypher first. Safe to run more than once (MERGE throughout).
//
// {len(gen.complaints)} closed complaint histories from {len(gen.customers)} customers, {ALL[0]} to {ALL[1]}.
//
// Patterns built in (what GDS should be able to find):
//   - Card fraud: skimming, merchant breaches, account takeover, known-party use
//   - Zelle: impersonation scams, purchase scams, takeover payments
//   - Overdraft fees: posting order, opt-out defect, funds availability
//   - Accounts and cards opened without consent (sales incentives)
//   - Mortgage escrow, loan modification, misapplied payments
//   - Auto loan insurance placed in error
//   - Credit reporting errors
// Time waves: skimming spike {SKIM_WAVE[0]} to {SKIM_WAVE[1]} (FL, TX, AZ),
//   opt-out defect {OPTOUT_DEFECT[0]} to {OPTOUT_DEFECT[1]}, modification tool defect until
//   {MOD_DEFECT[1]}, insurance vendor problems mostly before {CPI_VENDOR[1]},
//   posting-order fees until {POSTING_ERA[1]}, sales-practice complaints mostly
//   before {EARLY_SALES[1]} (CA, AZ), scams and account takeovers rising.
// Chains (one customer, linked complaints): unauthorized account -> fees ->
//   credit inquiry, auto insurance -> credit report, escrow -> modification,
//   misapplied payment -> credit report, account takeover -> Zelle.
// "No bank error" root cause appears across several patterns.
// ===================================================================
""")

    out.append("// ---- Products ----")
    out.append(f"UNWIND {cy(PRODUCTS)} AS name\nMERGE (:Product {{name: name}});\n")
    out.append("// ---- Reasons (CFPB complaint database issue / sub-issue names) ----")
    out.append(f"UNWIND {cy(REASONS)} AS name\nMERGE (:Reason {{name: name}});\n")
    out.append("// ---- Procedures ----")
    out.append(f"UNWIND {cy([list(p) for p in PROCEDURES])} AS p\n"
               "MERGE (n:Procedure {code: p[0]})\nSET n.name = p[1], n.description = p[2];\n")
    out.append("// ---- Root causes ----")
    out.append(f"UNWIND {cy([list(r) for r in ROOT_CAUSES])} AS rc\n"
               "MERGE (n:RootCause {code: rc[0]})\nSET n.name = rc[1], n.category = rc[2];\n")

    out.append("// ---- Customers ----")
    for i in range(0, len(gen.customers), 200):
        rows = [[c["id"], c["state"], c["zip"], c["tags"]] for c in gen.customers[i:i + 200]]
        out.append("UNWIND [\n  " + ",\n  ".join(cy(r) for r in rows) + "\n] AS c\n"
                   "MERGE (n:Customer {customerId: c[0]})\n"
                   "SET n.state = c[1], n.zipCode = c[2], n.tags = c[3];\n")

    out.append("// ---- Complaints with investigation, evidence, root causes and resolution ----")
    out.append("// ev: [evidence type, description, root cause it supports or null]")
    out.append("// res: [resolution type, monetary relief, description]")
    for i in range(0, len(gen.complaints), BATCH):
        rows = []
        for c in gen.complaints[i:i + BATCH]:
            rows.append(cy({
                "id": c["id"], "cust": c["cust"], "date": c["date"], "ch": pick(channels),
                "prod": c["prod"], "rsn": c["rsn"], "txt": c["txt"], "proc": c["proc"],
                "days": c["days"], "rc": c["rc"], "ev": c["ev"], "res": c["res"],
                "late": c["late"], "disputed": c["disputed"]}))
        out.append(f"// batch {i // BATCH + 1}\nUNWIND [\n  " + ",\n  ".join(rows) + "\n] AS c" + LOAD_COMPLAINTS)

    OUT.write_text("\n".join(out), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    random.seed(args.seed)

    gen = Generator()
    gen.run()
    write(gen, args.seed)

    print(f"Wrote {OUT.name}: {len(gen.complaints)} complaints, {len(gen.customers)} customers")
    repeat = Counter(c["cust"] for c in gen.complaints)
    print(f"  customers with more than one complaint: {sum(1 for v in repeat.values() if v > 1)}")
    for reason, n in Counter(c["rsn"] for c in gen.complaints).most_common():
        print(f"  {n:4d}  {reason}")


if __name__ == "__main__":
    main()
