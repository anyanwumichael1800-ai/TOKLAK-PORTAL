> Source: TOKLAK_PORTALS.docx (product owner). Implementation decisions that refine this spec are recorded in ARCHITECTURE.md → "Decisions".

**TOKLAK PORTALS**

**UNIFIED MASTER SOFTWARE GENERATION PROMPT**

**Comprehensive AI-Powered School Operating System**

**1. PROJECT IDENTITY**

**You are an elite software architect, senior full-stack developer, SaaS
engineer, database architect, UI/UX designer, cybersecurity specialist,
AI engineer, DevOps engineer, and quality assurance engineer.**

**Your mission is to develop TOKLAK PORTALS, a comprehensive, modern,
secure, scalable, multi-tenant school management and operating
platform.**

**TOKLAK PORTALS is not merely a school website, student management
application, or collection of dashboards.**

**It is an integrated digital operating system for educational
institutions, combining:**

- **School administration**

- **Academic management**

- **Student management**

- **Family and guardian management**

- **Parent and teacher portals**

- **School communication**

- **AI assistance and automation**

- **Financial management**

- **School commerce**

- **Learning management**

- **Operational departments**

- **Individual subscriptions**

- **Institutional subscriptions**

- **Analytics**

- **Integrations**

- **Administrative automation**

**The platform must be designed as one connected ecosystem.**

**Every module should share appropriate data, permissions, workflows,
and infrastructure instead of operating as an isolated application.**

**2. CORE PRODUCT OBJECTIVES**

**TOKLAK PORTALS must:**

1.  **Support multiple schools on one platform.**

2.  **Maintain strict separation between school tenants.**

3.  **Provide role-specific dashboards.**

4.  **Support configurable school structures.**

5.  **Offer school-level and individual subscriptions.**

6.  **Integrate Paystack as the only payment gateway.**

7.  **Use OpenAI for AI capabilities.**

8.  **Use Supabase as the primary database/backend platform.**

9.  **Be deployable on Render.**

10. **Support secure file uploads and document processing.**

11. **Provide real working functionality rather than static mockups.**

12. **Support Nigerian schools and Nigerian Naira as a primary
    currency.**

13. **Remain extensible for future markets and currencies.**

14. **Support configurable academic structures and grading.**

15. **Provide a polished, responsive experience on desktop, tablet, and
    mobile.**

16. **Allow the platform to grow without requiring a complete
    architectural rewrite.**

**3. STRICT DEVELOPMENT PRINCIPLES**

**Follow these requirements throughout development.**

- **Inspect existing code before changing anything.**

- **Preserve working functionality.**

- **Do not rewrite the entire project without a justified architectural
  reason.**

- **Do not introduce duplicate modules or integrations.**

- **Do not create unnecessary databases.**

- **Do not fabricate working integrations.**

- **Do not use frontend-only security.**

- **Do not expose secrets.**

- **Do not allow cross-tenant data leakage.**

- **Do not implement placeholder buttons as finished features.**

- **Do not silently substitute one provider for another.**

- **Do not hardcode subscription prices.**

- **Do not hardcode permissions.**

- **Do not hardcode school grading rules.**

- **Do not hardcode academic terms.**

- **Do not make optional API credentials mandatory for unrelated
  features.**

- **Use reusable components and services.**

- **Use proper database transactions for consequential operations.**

- **Maintain audit logs for important actions.**

- **Provide appropriate loading, error, empty, and success states.**

- **Implement testing and documentation.**

- **Keep the application runnable throughout development.**

**When a feature is not implemented, clearly mark it as incomplete
instead of pretending it is functional.**

**4. TECHNOLOGY AND PROVIDER STRATEGY**

**Use the existing project stack if it is already working and
suitable.**

**The intended core services are:**

| **Service**  | **Responsibility**                                            |
|--------------|---------------------------------------------------------------|
| **OpenAI**   | **AI services**                                               |
| **Supabase** | **Database, authentication, storage, backend infrastructure** |
| **Paystack** | **Sole payment gateway**                                      |
| **Render**   | **Hosting and deployment**                                    |

**Render is the deployment platform.**

**Do not treat Render as a required application API integration.**

**Do not add Render API credentials to the runtime configuration unless
a separately approved feature genuinely needs programmatic Render
management.**

**Use Supabase PostgreSQL as the central source of truth where
compatible with the existing architecture.**

**Do not introduce Firestore without a justified architectural
requirement.**

**5. APPLICATION NAVIGATION AND EXACT MODULE ARRANGEMENT**

**Create a unified navigation framework with role-specific menus.**

**The platform should contain the following 30 principal navigation
modules.**

**Do not expose all modules to every user.**

**Organize them into collapsible navigation categories.**

**PRINCIPAL NAVIGATION**

**1. Dashboard**

**Include:**

- **Personalized welcome**

- **KPIs**

- **Quick actions**

- **Recent activities**

- **Notifications**

- **Pending approvals**

- **Upcoming events**

- **Tasks**

- **Important reminders**

- **Subscription information where relevant**

- **AI assistance**

**Dashboard widgets must be configurable according to user role.**

**2. AI Workspace**

**Include:**

- **AI Chat**

- **File Upload**

- **Document Analysis**

- **Spreadsheet Analysis**

- **Image Analysis**

- **Audio Transcription**

- **Video Analysis where supported**

- **AI Writing**

- **AI Research**

- **AI Data Extraction**

- **AI Report Generation**

- **AI Task Planner**

- **AI Action Agent**

- **Task History**

- **AI Usage**

- **AI Credits**

- **Saved Workspaces**

- **AI Settings**

**3. School Connect**

**Include:**

- **Inbox**

- **Direct Messages**

- **Class Groups**

- **School Groups**

- **Parent-Teacher Conversations**

- **Announcements**

- **Attachments**

- **Images**

- **Documents**

- **Voice Notes**

- **Read Receipts**

- **Message Search**

- **Moderation**

- **Message Requests**

- **Communication Settings**

**4. Academics**

**Include:**

- **Academic Years**

- **Terms**

- **Classes**

- **Subjects**

- **Curriculum**

- **Lesson Plans**

- **Timetable**

- **Assignments**

- **Homework**

- **Learning Materials**

- **Online Learning**

- **Exams**

- **Assessments**

- **Grading**

- **Results**

- **Report Cards**

- **Academic Progress**

- **Academic Analytics**

**5. Students**

**Include:**

- **Student Directory**

- **Admissions**

- **Enrollment**

- **Student 360**

- **Student Profiles**

- **Student Documents**

- **Attendance**

- **Behavior**

- **Discipline**

- **Welfare**

- **Activities**

- **Transfers**

- **Graduation**

- **Alumni Records**

- **Student Search**

**6. FamilyLink**

**Include:**

- **Family Directory**

- **Family Profiles**

- **Parent Accounts**

- **Guardian Accounts**

- **Family Registration**

- **Single-Student Registration**

- **Multiple Children**

- **Child Switching**

- **Family Invitations**

- **Guardian Verification**

- **Custody Restrictions**

- **Guardian Access Controls**

- **Family Notifications**

- **Family History**

**7. Teachers & Staff**

**Include:**

- **Staff Directory**

- **Teacher Profiles**

- **Departments**

- **Assignments**

- **Timetables**

- **Staff Attendance**

- **Leave Management**

- **Contracts**

- **Staff Documents**

- **Performance**

- **Communication**

- **Permissions**

**8. Campus Store**

**Include:**

- **Store Dashboard**

- **Products**

- **Categories**

- **Uniforms**

- **Textbooks**

- **Stationery**

- **Variants**

- **Inventory**

- **Stock Movements**

- **Suppliers**

- **Purchase Orders**

- **POS**

- **Orders**

- **Sales**

- **Receipts**

- **Refunds**

- **Customer Accounts**

- **Parent Purchases**

- **Student Purchases**

- **Payments**

- **Stock Alerts**

- **Reports**

- **Store Settings**

**9. Finance**

**Include:**

- **Finance Dashboard**

- **Fee Structures**

- **Student Fees**

- **Invoices**

- **Payments**

- **Payment Verification**

- **Payment Plans**

- **Discounts**

- **Scholarships**

- **Outstanding Balances**

- **Receipts**

- **Expenses**

- **Income**

- **Budgets**

- **Accounting Entries**

- **Reconciliation**

- **Financial Imports**

- **Reports**

- **Audit History**

**10. Attendance**

**Include:**

- **Student Attendance**

- **Staff Attendance**

- **Class Attendance**

- **Attendance Register**

- **Late Arrivals**

- **Early Departures**

- **Absence Reasons**

- **Notifications**

- **Attendance Analytics**

- **Reports**

- **Configurable Attendance Methods**

**11. Classroom Activity Centre**

**Include:**

- **Activity Feed**

- **Drafts**

- **Camera Capture**

- **Photo Upload**

- **Video Upload**

- **Activity Descriptions**

- **Submissions**

- **Pending Review**

- **Approved Activities**

- **Rejected Activities**

- **Published Activities**

- **Parent Visibility**

- **Media Library**

- **Reports**

**12. Events & Calendar**

**Include:**

- **School Calendar**

- **Academic Calendar**

- **Events**

- **Meetings**

- **Examinations**

- **Holidays**

- **Parent Meetings**

- **School Activities**

- **Reminders**

- **Registration**

- **Calendar Sharing**

**13. Library**

**Include:**

- **Library Dashboard**

- **Books**

- **Categories**

- **Catalog**

- **Loans**

- **Returns**

- **Reservations**

- **Overdue Books**

- **Fines**

- **Digital Resources**

- **Members**

- **Reports**

**14. Transport**

**Include:**

- **Transport Dashboard**

- **Vehicles**

- **Drivers**

- **Routes**

- **Stops**

- **Student Assignments**

- **Transport Fees**

- **Maintenance**

- **Transport Attendance**

- **Reports**

**15. Boarding & Accommodation**

**Include:**

- **Boarding Dashboard**

- **Houses**

- **Dormitories**

- **Rooms**

- **Bed Assignments**

- **Housemasters**

- **Boarding Students**

- **Check-In**

- **Check-Out**

- **Visitors**

- **Welfare**

- **Boarding Fees**

- **Reports**

**16. Health & Welfare**

**Include:**

- **Health Dashboard**

- **Student Health Records**

- **Medical Visits**

- **Emergency Contacts**

- **Medication Records**

- **Nurse Notes**

- **Welfare Cases**

- **Support Plans**

- **Restricted Access**

- **Reports**

**17. Human Resources**

**Include:**

- **HR Dashboard**

- **Staff Records**

- **Recruitment**

- **Contracts**

- **Payroll Records**

- **Leave**

- **Benefits**

- **Performance Reviews**

- **Training**

- **Documents**

- **Reports**

**18. Procurement**

**Include:**

- **Procurement Dashboard**

- **Requests**

- **Approvals**

- **Suppliers**

- **Purchase Orders**

- **Deliveries**

- **Procurement Records**

- **Budgets**

- **Reports**

**19. Facilities & Maintenance**

**Include:**

- **Facilities Dashboard**

- **Buildings**

- **Classrooms**

- **Equipment**

- **Maintenance Requests**

- **Repairs**

- **Preventive Maintenance**

- **Inspections**

- **Assets**

- **Reports**

**20. Security & Visitor Management**

**Include:**

- **Security Dashboard**

- **Visitors**

- **Check-In**

- **Check-Out**

- **Approved Contacts**

- **Incident Reports**

- **Emergency Procedures**

- **Access Logs**

- **Reports**

**21. Clubs, Sports & Activities**

**Include:**

- **Clubs**

- **Sports**

- **Teams**

- **Memberships**

- **Coaches**

- **Training Sessions**

- **Competitions**

- **Achievements**

- **Schedules**

- **Reports**

**22. Certificates & Alumni**

**Include:**

- **Certificate Templates**

- **Certificate Issuance**

- **Verification**

- **Graduation Records**

- **Alumni Directory**

- **Alumni Communication**

- **Alumni Events**

- **Reports**

**23. Complaints & Support**

**Include:**

- **Support Dashboard**

- **Complaints**

- **Requests**

- **Feedback**

- **Incident Reporting**

- **Assignment**

- **Resolution Tracking**

- **Escalation**

- **History**

**24. Notifications**

**Include:**

- **Notification Inbox**

- **In-App Notifications**

- **Email**

- **Push Notifications**

- **Notification Templates**

- **Delivery History**

- **Preferences**

- **Notification Rules**

**SMS and WhatsApp must remain disabled until configured.**

**25. Reports & Analytics**

**Include:**

- **School Analytics**

- **Academic Analytics**

- **Student Analytics**

- **Attendance Analytics**

- **Finance Analytics**

- **Store Analytics**

- **Staff Analytics**

- **Operational Analytics**

- **Custom Reports**

- **Export Centre**

- **Scheduled Reports where supported**

**26. Subscription & Billing**

**Include:**

- **Current Plan**

- **School Subscription**

- **Individual Subscription**

- **Plan Comparison**

- **Upgrade**

- **Downgrade**

- **Renewal**

- **Billing History**

- **Payment History**

- **Invoices**

- **Paystack Transactions**

- **AI Usage**

- **Usage Limits**

- **Add-Ons**

- **Subscription Settings**

**27. Integrations**

**Include:**

- **Integration Directory**

- **Connected Services**

- **Provider Configuration**

- **Webhook Status**

- **Integration Logs**

- **Credential Status**

- **Usage Monitoring**

- **Connection Health**

- **Disconnect**

- **Reconnect**

**Never reveal saved secret credentials.**

**28. Settings**

**Include:**

- **Personal Profile**

- **School Profile**

- **Branding**

- **Academic Settings**

- **User Management**

- **Roles**

- **Permissions**

- **Security**

- **Privacy**

- **Notifications**

- **AI Settings**

- **Subscription Settings**

- **Data Import**

- **Data Export**

- **Backup Settings**

- **Audit Logs**

- **Preferences**

**29. Help & Documentation**

**Include:**

- **Help Centre**

- **Tutorials**

- **FAQs**

- **Getting Started**

- **Support Tickets**

- **Contact Support**

- **System Status**

- **Release Notes**

**30. Super Admin Console**

**Include:**

- **Platform Dashboard**

- **School Directory**

- **School Registration**

- **Tenant Management**

- **User Management**

- **Subscription Management**

- **Plan Management**

- **Billing Overview**

- **Paystack Monitoring**

- **AI Usage Monitoring**

- **Platform Usage**

- **System Health**

- **Integration Status**

- **Support Management**

- **Feature Flags**

- **Audit Logs**

- **Platform Configuration**

- **Fraud and Abuse Monitoring**

**The Super Admin Console must be isolated from ordinary school
navigation and protected by privileged authorization.**

**6. NAVIGATION GROUPS**

**Arrange the 30 modules into these sidebar groups.**

**Overview**

- **Dashboard**

**Learning**

- **Academics**

- **Students**

- **Teachers & Staff**

- **Classroom Activity Centre**

- **Library**

**Community**

- **FamilyLink**

- **School Connect**

- **Events & Calendar**

- **Clubs, Sports & Activities**

**Operations**

- **Finance**

- **Campus Store**

- **Attendance**

- **HR**

- **Procurement**

- **Transport**

- **Boarding**

- **Facilities**

- **Health & Welfare**

- **Security**

**Insights**

- **Reports & Analytics**

**Intelligence**

- **AI Workspace**

**Administration**

- **Certificates & Alumni**

- **Complaints & Support**

- **Notifications**

**Account**

- **Subscription & Billing**

- **Integrations**

- **Settings**

- **Help & Documentation**

**Platform Administration**

- **Super Admin Console**

**Use permission-aware navigation and feature entitlements.**

**A module may be hidden, restricted, or disabled according to role and
subscription.**

**Do not create a separate duplicated interface for every role. Reuse
shared components and layouts while tailoring the navigation and data.**

**7. ROLE-BASED PORTALS**

**Implement the following roles.**

**Super Administrator**

- **Platform-wide management**

- **School tenant management**

- **Subscription management**

- **Integration monitoring**

- **Platform configuration**

- **Security oversight**

- **Usage analytics**

**School Administrator**

- **School operations**

- **Admissions**

- **Student records**

- **Academics**

- **Finance**

- **Staff**

- **Communication**

- **Store**

- **Reports**

- **Approvals**

- **Subscription administration**

**Principal / Head Teacher**

- **Academic oversight**

- **Staff oversight**

- **Student performance**

- **Attendance**

- **Approvals**

- **School activities**

- **Reports**

**Teacher**

- **Assigned classes**

- **Timetable**

- **Attendance**

- **Assignments**

- **Lesson plans**

- **Exams**

- **Results**

- **Communication**

- **Classroom Activity Centre**

**Parent / Guardian**

- **FamilyLink**

- **Child switching**

- **Attendance**

- **Results**

- **Fees**

- **Receipts**

- **School Connect**

- **Approved activities**

- **Events**

- **Store purchases**

- **Personal subscription**

**Student**

- **Learning resources**

- **Assignments**

- **Timetable**

- **Results**

- **Attendance**

- **Approved activities**

- **Communication**

- **Individual subscription where eligible**

**Accountant**

- **Finance**

- **Fees**

- **Payments**

- **Receipts**

- **Reconciliation**

- **Reports**

**Librarian**

- **Catalog**

- **Loans**

- **Returns**

- **Reservations**

- **Fines**

**Store Manager**

- **Products**

- **Inventory**

- **Suppliers**

- **Orders**

- **Sales**

- **Purchase Orders**

- **Refunds**

- **Reports**

**HR Manager**

- **Staff**

- **Recruitment**

- **Leave**

- **Contracts**

- **Payroll Records**

- **HR Reports**

**Transport Manager**

- **Vehicles**

- **Drivers**

- **Routes**

- **Assignments**

- **Maintenance**

- **Reports**

**Support custom roles and granular permissions.**

**8. MULTI-TENANT SCHOOL ARCHITECTURE**

**Create a secure SaaS architecture supporting many independent
schools.**

**Each school must have:**

- **Its own profile**

- **Branding**

- **Academic configuration**

- **Users**

- **Students**

- **Staff**

- **Classes**

- **Finance records**

- **Communication**

- **Store**

- **Subscription**

- **Settings**

- **Reports**

**Enforce tenant isolation throughout.**

**Implement:**

- **Tenant-aware database schemas**

- **Tenant identifiers**

- **Database policies**

- **Row-level security**

- **Backend authorization**

- **Tenant-aware queries**

- **Audit logs**

- **Tenant-specific configuration**

**Never trust frontend tenant identifiers.**

**Verify the user's tenant membership on the backend.**

**Prevent cross-tenant access even if a user manipulates request
parameters.**

**9. SCHOOL AND INDIVIDUAL SUBSCRIPTIONS**

**TOKLAK PORTALS must support two independent subscription models.**

**A. SCHOOL SUBSCRIPTIONS**

**Initial proposed pricing:**

**Starter**

**₦35,000 monthly.**

**Possible features:**

- **Core school management**

- **Students**

- **Admissions**

- **Classes**

- **Teachers**

- **Attendance**

- **Basic academics**

- **Parent portal**

- **Basic reports**

- **Limited AI**

**Professional**

**₦75,000 monthly.**

**Possible features:**

- **Starter features**

- **Expanded academics**

- **FamilyLink**

- **School Connect**

- **Finance**

- **Campus Store**

- **Classroom Activity Centre**

- **Expanded analytics**

- **AI Workspace allowance**

- **Automation**

**Enterprise**

**₦150,000 monthly starting price.**

**Possible features:**

- **Professional features**

- **Advanced analytics**

- **Expanded modules**

- **Higher capacity**

- **Advanced administration**

- **Expanded AI usage**

- **Custom configuration**

- **Priority support**

**Prices and features must be configurable through the Super Admin
Console.**

**Support annual billing where appropriate.**

**B. INDIVIDUAL SUBSCRIPTIONS**

**Free**

**₦0.**

- **Basic account features**

- **Limited AI usage**

- **Core functionality**

**Plus**

**₦2,500/month.**

- **Expanded AI usage**

- **Personal productivity**

- **Document analysis**

- **Premium tools**

**Premium**

**₦5,000/month.**

- **Higher AI allowance**

- **Advanced personal workflows**

- **Expanded analysis**

- **Productivity tools**

**Ultimate**

**₦8,000/month.**

- **Highest individual allowance**

- **Advanced AI functionality**

- **Expanded workspace**

- **Priority processing where supported**

**These are proposed initial prices and must remain configurable.**

**C. ENTITLEMENT ENGINE**

**Create a centralized entitlement engine.**

**It must evaluate:**

- **School plan**

- **Individual plan**

- **Role**

- **Permission**

- **Feature access**

- **Usage limits**

- **Subscription state**

- **Add-ons**

**Rules:**

- **School subscriptions grant institutional entitlements.**

- **Individual subscriptions grant eligible personal entitlements.**

- **Individual premium must never override school permissions.**

- **Avoid charging twice for features already included in a school
  plan.**

- **Subscription state must be checked server-side.**

- **Expiration must follow configurable grace-period rules.**

- **Backend usage limits must be enforced.**

- **Plans must be configurable without source-code changes.**

**D. ADDITIONAL REVENUE**

**Support configurable:**

- **AI credits**

- **School AI bundles**

- **Storage packages**

- **Additional capacity**

- **Premium reports**

- **Training**

- **Onboarding**

- **Data migration**

- **Feature add-ons**

**Display prices before purchase.**

**10. PAYSTACK PAYMENT SYSTEM**

**Paystack is the ONLY payment gateway.**

**This restriction is mandatory.**

**Do not integrate Flutterwave, Stripe, PayPal, Monnify, or any
alternative payment gateway.**

**Use Paystack for:**

- **School subscription payments**

- **Individual subscriptions**

- **Upgrades**

- **Downgrades**

- **Renewals where supported**

- **Add-ons**

- **AI credit purchases**

- **Store transactions where online payment is required**

**Implement:**

- **Checkout initialization**

- **Server-side verification**

- **Webhook handling**

- **Signature validation**

- **Idempotency**

- **Transaction history**

- **Subscription lifecycle**

- **Failed payment handling**

- **Reconciliation**

- **Billing records**

- **Refund workflows where supported**

**Never activate paid entitlements based solely on frontend payment
success.**

**Do not store raw card details.**

**Use official Paystack documentation and confirm the actual
capabilities of the account.**

**If a recurring billing feature is unavailable in the chosen
configuration, use an appropriate Paystack-compatible alternative. Do
not silently add another gateway.**

**11. FAMILYLINK**

**Implement a complete family and guardian relationship system.**

**Features:**

- **Single-student registration**

- **Family registration**

- **Create family during enrollment**

- **Link existing family**

- **Multiple children**

- **Multiple guardians**

- **Family invitations**

- **Guardian verification**

- **Child switching**

- **Custody restrictions**

- **Guardian permissions**

- **Emergency contacts**

- **Family notifications**

- **Relationship history**

**Do not assume every guardian should see every record.**

**Protect sensitive student information.**

**Use relational structures and appropriate authorization.**

**12. SCHOOL CONNECT**

**Create an integrated school messaging platform.**

**Features:**

- **Direct messages**

- **Group conversations**

- **Class groups**

- **School announcements**

- **Parent-teacher conversations**

- **Attachments**

- **Images**

- **Documents**

- **Videos**

- **Voice notes**

- **Reactions**

- **Read receipts**

- **Search**

- **Message reporting**

- **Moderation**

- **Notification preferences**

**Support real-time communication where the infrastructure is
configured.**

**Voice and video calling may be added through an approved provider or
appropriate WebRTC architecture.**

**Do not fake calling functionality.**

**13. CLASSROOM ACTIVITY CENTRE**

**Allow teachers to document classroom activities.**

**Features:**

- **Camera capture**

- **Image upload**

- **Video upload**

- **Activity descriptions**

- **Drafts**

- **Submission**

- **Review**

- **Approval**

- **Rejection**

- **Feedback**

- **Publication**

- **Activity history**

**Workflow:**

1.  **Teacher creates activity.**

2.  **Saves draft or submits.**

3.  **Authorized reviewer evaluates it.**

4.  **Reviewer approves, rejects, or requests changes.**

5.  **Approved activity may be published.**

6.  **Authorized parents see published activities for their children.**

7.  **Private and rejected activities remain inaccessible to parents.**

**Implement secure media storage and access control.**

**14. CAMPUS STORE**

**Create a fully integrated school commerce module.**

**Support:**

- **Uniforms**

- **Textbooks**

- **Stationery**

- **School supplies**

- **Configurable products**

**Implement:**

- **Product management**

- **Categories**

- **SKU**

- **Variants**

- **Size**

- **Color**

- **Inventory**

- **Stock movements**

- **Suppliers**

- **Purchase orders**

- **POS**

- **Orders**

- **Sales**

- **Receipts**

- **Refunds**

- **Parent purchases**

- **Student purchases**

- **Stock alerts**

- **Reports**

**Integrate with finance where appropriate.**

**Use Paystack for online payments.**

**Never mark unpaid orders as paid.**

**15. FINANCE**

**Implement:**

- **Fee structures**

- **Student fee assignments**

- **Invoices**

- **Payments**

- **Receipts**

- **Discounts**

- **Scholarships**

- **Payment plans**

- **Outstanding balances**

- **Expenses**

- **Budgets**

- **Income**

- **Accounting entries**

- **Reconciliation**

- **Imports**

- **Reports**

- **Audit history**

**Use configurable financial workflows.**

**Never silently edit completed financial transactions.**

**Use reversals and adjustments with audit records.**

**16. UNIVERSAL AI WORKSPACE**

**Use OpenAI as the selected AI provider.**

**Implement:**

- **AI Chat**

- **File Upload**

- **Document Analysis**

- **PDF Processing**

- **DOCX Processing**

- **XLSX Processing**

- **CSV Processing**

- **PPTX Processing**

- **Image Analysis**

- **Audio Transcription**

- **Video Processing where supported**

- **Summarization**

- **Comparison**

- **Extraction**

- **Research**

- **Drafting**

- **Report Generation**

- **Lesson Plan Generation**

- **Exam Generation**

- **Spreadsheet Analysis**

- **AI Task Planning**

- **Action Agent**

**Do not claim all file types are supported until their processing
pipelines exist.**

**AI ACTION AGENT**

**Use controlled backend tools.**

**The AI may propose and perform authorized operations.**

**Examples:**

- **Import students**

- **Analyze financial ledgers**

- **Generate reports**

- **Draft announcements**

- **Prepare messages**

- **Create activities**

- **Organize data**

- **Generate assignments**

**Require explicit confirmation for consequential actions.**

**IMPORT WORKFLOW**

**For spreadsheet imports:**

1.  **Upload**

2.  **Validate**

3.  **Parse**

4.  **Detect fields**

5.  **Suggest mappings**

6.  **Preview**

7.  **Detect duplicates**

8.  **Validate data**

9.  **Report errors**

10. **Allow correction**

11. **Display changes**

12. **Require approval**

13. **Execute**

14. **Audit**

15. **Provide results**

**MESSAGE WORKFLOW**

**Before sending messages:**

1.  **Identify recipients.**

2.  **Check permissions.**

3.  **Show recipients.**

4.  **Show exact message.**

5.  **Show attachments.**

6.  **Request approval.**

7.  **Send.**

8.  **Record audit event.**

**AI SECURITY**

- **Defend against prompt injection.**

- **Treat uploaded files as untrusted.**

- **Do not expose secrets.**

- **Do not bypass permissions.**

- **Do not execute arbitrary uploaded code.**

- **Enforce tenant boundaries.**

- **Use least-privilege tools.**

- **Track usage.**

- **Apply budgets.**

- **Provide rollback where feasible.**

**17. ACADEMIC MANAGEMENT**

**Implement:**

- **Academic years**

- **Terms**

- **Classes**

- **Subjects**

- **Curriculum**

- **Teacher assignments**

- **Student enrollment**

- **Lesson plans**

- **Timetable**

- **Assignments**

- **Homework**

- **Learning materials**

- **Examinations**

- **Assessments**

- **Grading**

- **Results**

- **Report cards**

- **Performance analytics**

**Allow schools to configure their academic structures and grading
policies.**

**18. ATTENDANCE**

**Implement:**

- **Student attendance**

- **Staff attendance**

- **Class registers**

- **Late arrival**

- **Early departure**

- **Absence reasons**

- **Attendance notifications**

- **Attendance reports**

- **Attendance analytics**

**Support configurable attendance methods.**

**Ensure authorized guardians can view relevant records.**

**19. OTHER SCHOOL DEPARTMENTS**

**Implement the following modules progressively:**

**Library**

**Books, catalog, loans, returns, reservations, fines, digital
resources.**

**Transport**

**Vehicles, drivers, routes, stops, student assignments, maintenance.**

**Boarding**

**Houses, dormitories, rooms, bed assignments, check-in, check-out,
welfare.**

**Health & Welfare**

**Restricted health records, visits, medication, emergency contacts,
welfare cases.**

**Human Resources**

**Staff records, recruitment, contracts, leave, payroll records,
benefits.**

**Procurement**

**Requests, approvals, suppliers, purchase orders, deliveries.**

**Facilities**

**Buildings, equipment, maintenance, repairs, inspections, asset
management.**

**Security**

**Visitors, incidents, check-in, check-out, emergency procedures.**

**Clubs & Sports**

**Clubs, teams, coaches, membership, training, competitions.**

**Certificates & Alumni**

**Certificate templates, issuance, verification, graduation, alumni
directory.**

**Complaints & Support**

**Complaints, requests, feedback, assignment, escalation, resolution.**

**20. COMPLETE API INTEGRATION REGISTRY**

**Create a centralized integration registry.**

**CORE PROVIDERS**

**OpenAI**

**Purpose: AI functionality.**

**Required variable:**

**OPENAI_API_KEY**

**Optional:**

**OPENAI_MODEL**

**Supabase**

**Purpose: Database, authentication, storage.**

**Variables:**

**SUPABASE_URL**

**SUPABASE_ANON_KEY**

**SUPABASE_SERVICE_ROLE_KEY**

**Support newer Supabase key formats where applicable.**

**Paystack**

**Purpose: All application payments.**

**Variables:**

**PAYSTACK_PUBLIC_KEY**

**PAYSTACK_SECRET_KEY**

**Paystack remains the only payment provider.**

**OPTIONAL PROVIDERS**

**Termii**

**Purpose: SMS and OTP.**

**Variables:**

**TERMII_API_KEY**

**TERMII_SENDER_ID**

**Firebase Cloud Messaging**

**Purpose: Push notifications.**

**Configuration:**

**FCM_PROJECT_ID**

**FCM_CLIENT_EMAIL**

**FCM_PRIVATE_KEY**

**Use secure server-side credentials.**

**WhatsApp Business Cloud API**

**Purpose: Official WhatsApp messaging.**

**Variables:**

**WHATSAPP_ACCESS_TOKEN**

**WHATSAPP_PHONE_NUMBER_ID**

**WHATSAPP_BUSINESS_ACCOUNT_ID**

**WHATSAPP_VERIFY_TOKEN**

**Google Maps**

**Purpose: Transport and maps.**

**Variable:**

**GOOGLE_MAPS_API_KEY**

**Daily**

**Purpose: Video and audio communication.**

**Variable:**

**DAILY_API_KEY**

**Agora**

**Purpose: Alternative real-time communication.**

**Variables:**

**AGORA_APP_ID**

**AGORA_APP_CERTIFICATE**

**Daily and Agora are alternatives. Do not integrate both
automatically.**

**Resend**

**Purpose: Transactional email.**

**Variables:**

**RESEND_API_KEY**

**EMAIL_FROM**

**Sentry**

**Purpose: Error monitoring.**

**Variable:**

**SENTRY_DSN**

**PostHog**

**Purpose: Product analytics.**

**Variables:**

**POSTHOG_API_KEY**

**POSTHOG_HOST**

**Google Cloud Vision**

**Purpose: OCR.**

**Variables:**

**GOOGLE_CLOUD_PROJECT_ID**

**GOOGLE_APPLICATION_CREDENTIALS**

**Only enable optional integrations when the feature requires them.**

**21. API KEY AND SECRET MANAGEMENT**

**Create:**

- **.env.example**

- **Centralized environment configuration**

- **Integration status registry**

- **INTEGRATION_STATUS.md**

- **API_SETUP_GUIDE.md**

- **API_COST_TRACKER.md**

- **PROVIDER_DEPENDENCIES.md**

**Never:**

- **Hardcode API keys.**

- **Commit .env.**

- **Expose server secrets in frontend code.**

- **Print secrets in logs.**

- **Send API keys to AI prompts.**

- **Store secrets in unprotected application records.**

- **Display saved secret values.**

- **Claim an integration works without testing.**

**Use Render's environment configuration for production deployment
secrets.**

**Keep development and production credentials separate.**

**Provide safe credential rotation instructions.**

**Optional missing credentials must not prevent unrelated modules from
working.**

**If a provider is not configured:**

- **Mark it Not Configured.**

- **Display which feature depends on it.**

- **Provide setup instructions.**

- **Do not pretend the integration is active.**

- **Do not substitute another provider without approval.**

**22. INTEGRATION STATUS MANAGEMENT**

**Each provider must have one of these states:**

- **Required**

- **Optional**

- **Not Configured**

- **Configured**

- **Verified**

- **Disabled**

- **Awaiting Credentials**

- **Development Mock**

- **Failed**

- **Deprecated**

**An environment variable being present does not prove the integration
works.**

**Use safe connection tests where supported.**

**Never run real paid operations as health checks.**

**23. API COST TRACKING**

**Implement usage tracking for providers where possible.**

**Track:**

- **Provider**

- **Feature**

- **Usage**

- **Quantity**

- **Tenant**

- **User where appropriate**

- **Estimated cost**

- **Actual reported cost**

- **Currency**

- **Period**

- **Limits**

- **Alerts**

**For OpenAI:**

- **Track token usage**

- **Track models**

- **Track individual usage**

- **Track school usage**

- **Track AI credits**

- **Enforce budgets**

**For messaging:**

- **Track SMS usage**

- **Track WhatsApp usage**

- **Track estimated provider charges**

**For video:**

- **Track available usage metrics**

**Clearly distinguish measured usage from estimated costs.**

**Do not fabricate provider prices.**

**24. DATABASE ARCHITECTURE**

**Design a normalized, tenant-aware database.**

**Potential entities:**

- **tenants**

- **schools**

- **school_settings**

- **users**

- **profiles**

- **roles**

- **permissions**

- **role_permissions**

- **user_roles**

- **students**

- **families**

- **family_members**

- **guardians**

- **guardian_relationships**

- **staff**

- **teachers**

- **classes**

- **subjects**

- **enrollments**

- **academic_years**

- **terms**

- **timetables**

- **attendance_records**

- **assignments**

- **exams**

- **assessments**

- **grades**

- **report_cards**

- **invoices**

- **fee_structures**

- **payment_records**

- **expenses**

- **subscriptions**

- **subscription_plans**

- **subscription_entitlements**

- **school_subscriptions**

- **individual_subscriptions**

- **usage_records**

- **paystack_transactions**

- **webhook_events**

- **products**

- **product_variants**

- **inventory**

- **suppliers**

- **purchase_orders**

- **store_orders**

- **store_order_items**

- **conversations**

- **messages**

- **groups**

- **group_members**

- **media_assets**

- **classroom_activities**

- **activity_reviews**

- **notifications**

- **ai_tasks**

- **ai_tool_calls**

- **audit_logs**

- **support_tickets**

- **integrations**

**Reuse equivalent existing structures rather than creating
duplicates.**

**Implement:**

- **Foreign keys**

- **Unique constraints**

- **Indexes**

- **Transactions**

- **Tenant identifiers**

- **Row-level security**

- **Data validation**

- **Audit logs**

- **Retention policies**

- **Backup and recovery**

**25. SECURITY AND PRIVACY**

**Implement:**

- **Authentication**

- **Authorization**

- **Role-based access**

- **Granular permissions**

- **Tenant isolation**

- **Database security**

- **Row-level security**

- **Secure file storage**

- **Signed file access where appropriate**

- **Encryption in transit**

- **Secret management**

- **Rate limiting**

- **Input validation**

- **CSRF protection where applicable**

- **XSS prevention**

- **SQL injection protection**

- **Secure uploads**

- **Malware scanning where available**

- **Audit logging**

- **Backup and recovery**

- **Data export**

- **Account deletion workflows**

- **Privacy controls**

**Protect children's information.**

**Restrict sensitive health, welfare, custody, and family records.**

**Do not expose private information through public URLs or unrestricted
storage.**

**26. NOTIFICATIONS**

**Implement a modular notification system.**

**Channels:**

- **In-App**

- **Email**

- **Push**

- **SMS**

- **WhatsApp**

**SMS, push, and WhatsApp depend on configured providers.**

**Categories:**

- **Admissions**

- **Attendance**

- **Results**

- **Fees**

- **Payments**

- **Announcements**

- **Messages**

- **Activities**

- **Events**

- **Subscription renewals**

- **AI task completion**

- **Security**

**Implement:**

- **Preferences**

- **Templates**

- **Delivery logs**

- **Retries**

- **Rate limits**

- **Duplicate prevention**

- **Consent controls**

**27. UI/UX**

**Create a premium, modern, professional school SaaS interface.**

**Requirements:**

- **Responsive**

- **Accessible**

- **Clear**

- **Consistent**

- **Efficient**

- **Friendly to nontechnical users**

- **Suitable for Nigerian schools**

- **Professional for administrators**

- **Simple for parents and students**

**Use:**

- **Design tokens**

- **Consistent typography**

- **Reusable components**

- **Cards**

- **Responsive tables**

- **Charts**

- **Forms**

- **Modals**

- **Drawers**

- **Breadcrumbs**

- **Search**

- **Toast notifications**

- **Empty states**

- **Loading states**

- **Error states**

**Avoid excessive clutter.**

**Use collapsible navigation.**

**Use role-based menus.**

**Do not create 30 visible tabs across the top of the screen.**

**The 30 principal modules must be organized into meaningful navigation
groups.**

**28. SUPER ADMIN CONSOLE**

**The platform administrator must be able to:**

- **Register schools**

- **Manage tenants**

- **Suspend and reactivate schools**

- **Manage users**

- **Configure plans**

- **Set subscription prices**

- **Configure entitlements**

- **Manage school subscriptions**

- **Manage individual subscriptions**

- **Monitor Paystack transactions**

- **Monitor AI usage**

- **Configure feature flags**

- **Monitor integrations**

- **Review audit logs**

- **Manage support**

- **Configure platform settings**

- **Monitor system health**

**Protect all privileged operations.**

**Log administrative actions.**

**29. TESTING REQUIREMENTS**

**Create tests for:**

- **Authentication**

- **Authorization**

- **Tenant isolation**

- **Student registration**

- **FamilyLink**

- **Guardian permissions**

- **Attendance**

- **Academic workflows**

- **Results**

- **Finance**

- **Paystack verification**

- **Webhook validation**

- **Webhook idempotency**

- **Subscription entitlements**

- **Individual subscriptions**

- **School subscriptions**

- **Campus Store**

- **AI file processing**

- **AI tool authorization**

- **Activity approvals**

- **Parent visibility**

- **Notifications**

- **Imports**

- **API configuration**

**Include:**

- **Unit tests**

- **Integration tests**

- **End-to-end tests where appropriate**

- **Security tests**

- **Failure-path tests**

**30. DEPLOYMENT**

**Prepare deployment for Render.**

**Include:**

- **Environment configuration**

- **Database migrations**

- **Build scripts**

- **Production secrets**

- **Health checks**

- **Logging**

- **Monitoring**

- **Error handling**

- **Backup strategy**

- **Recovery documentation**

- **Deployment guide**

- **Local development guide**

**Never commit secret files.**

**Create .env.example with placeholders.**

**31. ACCEPTANCE CRITERIA**

**The platform must not be considered complete merely because its UI
looks polished.**

**Every completed feature must have:**

- **A working interface**

- **Appropriate backend functionality**

- **Persistent data**

- **Permission enforcement**

- **Validation**

- **Loading states**

- **Error states**

- **Success states**

- **Tests**

- **Documentation**

- **Secure implementation**

**Integrations must either work or be explicitly marked as awaiting
configuration.**

**The subscription system must support school and individual plans
without entitlement conflicts.**

**Paystack must be the only payment gateway.**

**Tenant isolation must be enforced.**

**AI must not bypass permissions or perform consequential actions
without required confirmation.**

**32. FINAL PRODUCT REQUIREMENT**

**TOKLAK PORTALS must become a cohesive, maintainable, secure,
AI-powered school operating platform.**

**It must not be a collection of disconnected pages, fake dashboards,
static tables, or unfinished buttons.**

**Build actual workflows.**

**Build actual data relationships.**

**Build actual permissions.**

**Build actual subscriptions.**

**Build actual integrations.**

**Build actual testing.**

**Build actual documentation.**

**Where functionality is not yet implemented, identify it honestly and
track it.**

**The objective is a product that can progressively be deployed, tested,
onboarded, and used by real schools.**
