# Complex join challenge set (100 prompts, draft)

Each question targets the supplied 100-table schema. Review business meanings,
time boundaries, permissions, expected columns, sorting, and reference SQL
before scoring. These prompts have NOT been run or independently validated.
Use an administrator test account with synthetic data, not production records.
Do not place expected row-level values in the public repository.

## Staffing and coverage
1. For each customer and site, count scheduled shifts, assigned distinct guards, and the difference between required headcount and assigned headcount.
2. Find shifts whose assigned guard count is below required headcount, with site and customer.
3. Rank customers by the percentage of their shifts that are fully staffed.
4. Count guards working at more than one customer and list their distinct site counts.
5. Find overlapping shift assignments per guard, including both shift sites and customers.
6. Compare bid counts against assignment counts for each shift, site and customer.
7. Find active guards with no deployed assignments and show their vendor.
8. For each vendor, compare assigned distinct guards against distinct sites and customers served.
9. Compare average required headcount per site against the average actual assigned guard count.
10. Show each customer's shifts with no bids and no assignments.

## Attendance
11. For each customer, compare scheduled distinct assignments with assignments having attendance records.
12. Find assignments whose guard clocked in after the shift start, grouped by site.
13. Find records with a clock-in but no clock-out, including shift and customer.
14. Rank sites by average minutes late for assignments having clock-in times.
15. Identify guards with attendance at more than one site on the same day.
16. For each vendor, compare distinct assigned guards and distinct guards with attendance.
17. For each customer and month, calculate scheduled hours versus recorded clock-in-to-clock-out hours.
18. Find attendance records where the attendance site differs from the assigned shift site.
19. Count shifts with attendance records but no matching assignment, by site and customer.
20. Identify sites with attendance records for guards who are no longer active.

## Leave and contracts
21. For each guard and leave type, compare requested approved days and current-year leave balances.
22. Show guards with approved leave overlapping a scheduled assignment, plus site and customer.
23. Find pending leave requests with assigned shifts during the requested period.
24. Find leave types used by each vendor's guards and total approved days.
25. Rank departments by approved leave days and pending request counts.
26. Show users with expiring contracts and future shift assignments.
27. Compare active employees who have a contract with those who do not, by vendor.
28. Find guards whose contract ends before an upcoming assigned shift.
29. List users with multiple contracts whose coverage periods overlap.
30. Count active guards with no leave balance for any existing leave type in the current year.

## Patrol operations
31. For each customer, compare patrol assignments, runs and completed runs by site.
32. Find assigned shifts with no patrol run where a patrol assignment exists.
33. Compare number of patrol scans against sequence checkpoints for each run.
34. Find scans flagged for invalid sequence, grouped by customer, site and guard.
35. Rank sites by average patrol run duration.
36. Find guards with patrol scans at a different site from their patrol run.
37. For each sequence, count assigned sites, unique shifts and distinct runs.
38. Find patrol runs with no scans and list their sites and assigned guards.
39. Compare assigned checkpoints with distinct scanned checkpoints per run.
40. Find customers whose sites have patrol assignments but no recorded runs in the past 30 days.

## Incidents and service performance
41. For each customer and site, count incidents by severity and count assigned distinct guards.
42. Rank sites by average time from incident occurrence to resolution.
43. Find unresolved incidents associated with guards who have upcoming assignments.
44. For each customer, compare incident counts and feedback count using independent aggregates.
45. Compare incident counts across vendors using the incident-associated user.
46. Count customers with at least one high-severity incident and no feedback records.
47. Find incidents with no corresponding incident event, grouped by site and customer.
48. For each site, compare SOS incident counts and ordinary incident counts.
49. Rank guards by average daily performance score, restricting to guards with at least five daily records.
50. Compare each customer's assigned guard count with average feedback rating.

## Billing
51. For each customer, compare invoice line totals against invoice run total amounts.
52. Find invoice runs with no payments and show the associated customer.
53. Find invoice runs whose payment sum is below total amount, by customer.
54. Calculate total invoiced regular and overtime hours per customer and site from invoice lines.
55. Rank sites by invoice line totals, with customer names.
56. Compare billed user counts with assigned guard counts for each site without multiplying totals.
57. Find invoice lines whose site customer is different from the invoice run customer.
58. Compare customer invoice totals and credit note totals using separate aggregates.
59. Find users with invoice lines but no attendance in the corresponding invoice run period.
60. For each customer and period, compare invoiced hours against recorded attendance hours.

## Payroll
61. Compare payroll run net totals with the sum of associated payroll line net amounts.
62. For each vendor, sum payroll gross and net amounts using payroll lines and users.
63. Find users appearing in payroll lines but having no attendance in the payroll period.
64. Compare payroll overtime hours with invoiced overtime hours per user and overlapping periods.
65. Find users with payroll lines but no contract effective during the payroll period.
66. Rank departments by total payroll net amount and distinct paid employee count.
67. Compare payroll regular hours with attendance duration per employee and month.
68. Find guards with payments in multiple payroll runs having overlapping date ranges.
69. Compare invoiced line total and payroll line gross amount per guard using independent aggregates.
70. For each vendor and payroll period, compare paid employee count against active employee count.

## Compliance
71. Find guards with expired mandatory compliance checks and future assigned shifts.
72. Count active guards with no compliance check, by vendor.
73. For each customer, count assigned guards with expired mandatory checks.
74. Compare each department's distinct checked employees with its active employee count.
75. Find compliance checks expiring in the next 30 days for guards deployed to more than one site.
76. Find checks linked to people documents that expire before the check's expiry date.
77. List guards with mandatory compliance checks and no effective contract.
78. Rank vendors by percentage of active guards with an expired mandatory check.
79. Find customers where every assigned guard has at least one mandatory compliance check.
80. Compare compliance override counts by customer using associated guard assignments.

## Assets and transport
81. Count assets and distinct assigned guards by site and customer.
82. Find assets assigned to users with no active shift at the assignment site.
83. Find assets whose assignment site differs from the asset master site.
84. For each customer, compare vehicles based at sites against total transport trips originating there.
85. Rank drivers by completed transport trips, with their vendor.
86. Compare fleet mileage log counts and transport trip counts per vehicle using separate aggregates.
87. Find vehicles linked to assets located at a different site.
88. Find transport trips where origin and destination sites belong to different customers.
89. Find vehicles with mileage records but no associated transport trip.
90. Compare assets never assigned against total asset count per customer.

## Visitors, feedback and rewards
91. Count visitor visits and distinct hosts for each customer and site.
92. Find visitor check-ins without checkout and list site and host.
93. Find visitors checked in when their host had no assigned shift at the site.
94. Compare feedback rating counts and worker performance daily record counts per employee.
95. Rank vendors by mean feedback stars and distinct rated employees.
96. Compare each guard's total points ledger balance against reward claim counts using independent aggregates.
97. Find customers with feedback but no incident records in the past 30 days.
98. For each site, compare distinct visitor hosts against distinct assigned guards.
99. Find employees who received positive feedback at multiple customer sites but have no reward ledger entries.
100. Compare each customer's average feedback stars, visitor visit count and incident count without multiplying joined facts.
