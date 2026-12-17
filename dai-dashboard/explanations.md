# What the sales dashboard does (app.py)

*A plain-language guide for finance. Written from the data engineering side.*

---

## In one paragraph

The dashboard reads every sales transaction the company has recorded. It adds customer and product details to each sale. Then it shows a one-page summary: how much we sold, how much we made on it, which products and customers drove it, and which bestsellers are running low on stock. You narrow the view with the filters on the left, and every number on the page updates to match.

The data currently covers **10 November to 19 November 2026**, about **9,500 sales lines**. All amounts are in **euros**.

---

## 1. Where the numbers come from

Three sources feed the dashboard:

| Source | What it is | What the dashboard uses it for |
|---|---|---|
| **Daily transaction files** | One file per day. Each row is one product line on one order (an order with 3 different products is 3 rows). | Every sales figure |
| **Customer list** | One row per customer | Loyalty tier, age, country, lifetime spend |
| **Product inventory** | One row per product (SKU) | Stock on hand, reorder level, product status, subcategory |

When it starts, the dashboard combines all the daily files into one table. It also tidies up formatting differences between days (for example, a day where amounts were stored as text instead of numbers). If someone adds a new day's file or changes one, the dashboard picks it up on its own the next time the page loads.

---

## 2. The key definitions

These are the definitions behind every figure on the page. The first four are what you'll want to check against how finance defines them.

| Term on the dashboard | How it is calculated | In plain words |
|---|---|---|
| **Gross revenue** | Price × quantity, minus discounts, **including VAT** | What the customer paid for the goods |
| **Net revenue** | Gross revenue **minus VAT** | What we keep from the goods after VAT |
| **Cost** | Quantity × the unit cost recorded on the sale | What the goods cost us |
| **Gross margin** | Net revenue − cost | Product-level profit |
| **Margin %** | Gross margin ÷ net revenue | Profit as a share of net sales |
| **Order** | A unique order number | One customer checkout, however many products are in it |

### What these figures do *not* include

- **Shipping charges are excluded** from revenue. Shipping is recorded on the order but not added to the totals.
- **Margin is product margin only.** It does not subtract shipping costs, payment fees, warehousing, marketing or overheads. It is not operating profit.
- **Discounts are already taken off.** Revenue is what was actually charged after promo codes and discounts.

---

## 3. Which orders count as "sales"

Every order has a status. By default the dashboard **counts only these three as sales:**

- ✅ **Delivered**
- ✅ **Shipped**
- ✅ **Processing** (paid, not yet shipped)

And it **leaves these out by default:**

- ❌ **Cancelled**
- ❌ **Returned**
- ❌ **Awaiting Payment**

You can change this in the sidebar under **"Statuses counted as sales."** This matters for finance. The default view is close to **"orders booked and paid, less cancellations and returns"**. It is not recognised revenue in the accounting sense, because it includes orders that have not shipped yet.

---

## 4. The controls on the left (filters)

| Filter | What it does |
|---|---|
| **Date range** | Limits the view to orders **placed** between two dates. This is the order date, not the shipping or delivery date. |
| **Show** | Limits to merchandise from particular shows / franchises |
| **Category** | Limits to product categories |
| **Shipping country** | Limits to orders shipped to particular countries |
| **Sales channel** | Limits to particular channels (e.g. web vs. other channels) |
| **Loyalty tier** | Limits to customers in particular loyalty tiers. Customers with no tier appear as **"Non-member."** |
| **Statuses counted as sales** | See section 3 |
| **Revenue: Net / Gross** | Switches every revenue figure on the page between excl. VAT (net) and incl. VAT (gross). Margin is always based on net. |

If you leave a filter empty, it includes **everything**.

---

## 5. What's on the page, top to bottom

### a) Headline figures (8 boxes)

| Figure | What it tells you |
|---|---|
| **Revenue** | Total sales for the period (net or gross, as chosen) |
| **Gross margin** | Euro profit on the goods, with the margin % in brackets |
| **Orders** | Number of distinct orders |
| **Average order value** | Revenue ÷ orders. The average basket size, excluding shipping. |
| **Units sold** | Total number of items sold |
| **Customers** | Number of distinct customers who bought |
| **Members' share of revenue** | Share of revenue from loyalty-programme members |
| **Cancelled / returned orders** | Share of all orders in the period that were cancelled or returned. This one ignores the status filter, so it always reflects the full picture. |

### b) Daily revenue chart

One bar per day for revenue, a line for gross margin, and a dotted line for the number of orders. Use it to spot strong and weak days, promotions, or a day where margin fell even though sales held up.

### c) Top 10 shows and top 10 categories

Two bar charts that rank shows and product categories by revenue. **The bar colour shows margin %**: darker means more profitable. You can see at a glance whether the biggest sellers are also the best earners. Hover over a bar to see units and margin.

### d) Customers

- **Revenue by loyalty tier.** Hover to see the number of customers and average order value per tier.
- **Revenue by customer age group** (under 25, 25–34, 35–44, 45–54, 55+, unknown).
- **Top 10 customers in the period.** Who spent the most in the selected period, next to their **lifetime spend**. Lifetime spend comes from the customer list, not from these daily files, so it covers more history than the dashboard does.

### e) Products & stock

- **Bestsellers table.** Products ranked by units sold, with current stock and reorder level. A **"Reorder?"** tick appears when stock is at or below the reorder level.
  - A switch shows **only the bestsellers that need reordering** (out of the top 50).
- **Revenue by product status.** How much of revenue comes from products in each catalogue status (for example active vs. discontinued).
- **Top subcategories** by revenue.

### f) Footnote

At the bottom, a line confirms how much data is loaded and which dates it covers.

---

## 6. Things I'd flag as your data engineer

These are not bugs. They are choices built into the dashboard that finance should know about before using the numbers in reporting.

1. **It's a management view, not the ledger.** The figures come from the order system, not from accounting. They will not tie out exactly to the P&L. Shipping income, refunds processed later, payment fees and timing differences all cause gaps.
2. **Returns disappear rather than reverse.** A returned order is simply left out of the default totals. The dashboard does not show a sale in one week and a refund in a later week. If an order is returned after the period, the past figures change.
3. **Revenue is dated by when the order was placed**, not when it shipped or was delivered. Under accounting rules, revenue is usually recognised on delivery, so the timing here runs ahead of the books.
4. **Cost is whatever unit cost was recorded on each sale.** If that cost is a standard cost rather than actual landed cost, the margin is only as accurate as that standard.
5. **Status is decided per order, not per product line.** If an order is "Shipped" but one item in it is still waiting for release (a pre-order, for example), that item still counts as sold. There are about 65 such lines in the current data.
6. **VAT rates differ by country** (19%–25.5% in this data). Net revenue removes the VAT actually charged on each line, so the net figures are comparable across countries.
7. **The reorder flag is a simple rule:** stock ≤ reorder level. It does not take sales speed or supplier lead times into account.
8. **Small date window.** With only 10 days of data, rates like margin % and return rate can move noticeably from one week to the next. Treat them as early signals, not trends.

---

## 7. The companion "Data exploration" page

A second page in the sidebar lets analysts browse the raw data, profile columns, build their own charts and pivot tables, and download filtered data to Excel/CSV. Customers' personal details are hidden there by default. The dashboard explained above is the summary view. The exploration page is for answering one-off questions.
